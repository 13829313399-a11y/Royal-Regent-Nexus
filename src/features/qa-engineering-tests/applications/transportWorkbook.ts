import type { Unzipped } from 'fflate'
import { validTransportColor, validTransportCount, type ApplicationForm } from './application'
import { firstPhotoRow, transportGrid, transportLayout, transportMergeCells, type CoverLink } from './transportLayout'
import { append, applicationBook, type XmlRuntime } from './workbookSheets'
import { addTransportPhotos } from './transportPhotoDrawing'

// Each Excel column runs the full height of the sheet. Collect the dividers
// used by all rows, then span unused dividers on rows with fewer parts.
function sheetColumns({ tests, photoTextRows }: ReturnType<typeof transportLayout>) {
  const widths: number[] = []
  const tracks = new Map<string, { names: string[]; cuts: number[] }>()
  // Captions follow the equal-width picture slots, independent of the seven test columns.
  const captionSlots = new Map<number, string[][]>()
  for (const note of photoTextRows) {
    if ('captions' in note) captionSlots.set(note.captions.length, note.captions.map(() => []))
  }
  const fullWidth = transportGrid.widths.reduce((sum, width) => sum + width, 0)
  let left = 0
  function letter(n: number) {
    let name = ''
    while (n > 0) {
      n--
      name = String.fromCharCode(65 + n % 26) + name
      n = Math.floor(n / 26)
    }
    return name
  }
  for (const [i, width] of transportGrid.widths.entries()) {
    const edges = new Set([0, 1])
    for (const test of tests) {
      const count = test.splits[i]!.length + 1
      for (let j = 1; j < count; j++) edges.add(j / count)
    }
    for (const count of captionSlots.keys()) {
      for (let j = 1; j < count; j++) {
        const offset = fullWidth * j / count - left
        if (offset > 0 && offset < width) edges.add(offset / width)
      }
    }
    const cuts = Array.from(edges).sort((a, b) => a - b)
    const names = cuts.slice(1).map((end, index) => {
      const start = cuts[index]!
      widths.push(width * (end - start))
      const name = letter(12 + widths.length)
      const middle = left + width * (start + end) / 2
      for (const [count, slots] of captionSlots) slots[Math.floor(middle * count / fullWidth)]!.push(name)
      return name
    })
    tracks.set(transportGrid.columns[i]!, { names, cuts })
    left += width
  }
  if (12 + widths.length > 16384) throw new Error('运输报告已超出 Excel 的列数限制，请减少拆分。')
  return { tracks, widths, captionSlots, lastColumn: letter(12 + widths.length) }
}

// The appendix shares row heights with the request and its anchored WPS controls.
function transportStyles(styles: Document) {
  function register(group: string, tag: string, attrs: Record<string, string> = {}) {
    const parent = styles.querySelector(group)!
    const id = String(parent.children.length)
    const node = append(parent, tag, attrs)
    parent.setAttribute('count', String(parent.children.length))
    return { node, id }
  }
  function font(size: number, bold = false, rgb = 'FF000000') {
    const { node, id } = register('fonts', 'font')
    if (bold) append(node, 'b')
    append(node, 'sz', { val: String(size) })
    append(node, 'color', { rgb })
    append(node, 'name', { val: '宋体' })
    append(node, 'charset', { val: '134' })
    return id
  }
  function border(outer?: 'left' | 'right', bottom = false) {
    const { node, id } = register('borders', 'border')
    for (const edge of ['left', 'right', 'top', 'bottom']) {
      const line = append(node, edge, { style: edge === outer || (bottom && edge === 'bottom') ? 'medium' : 'thin' })
      append(line, 'color', { rgb: 'FF000000' })
    }
    append(node, 'diagonal')
    return id
  }
  const grid = [border('left'), border(), border('right')]
  const bottom = [border('left', true), border(undefined, true), border('right', true)]
  const bodySize = 11
  const body = font(bodySize)
  // Font IDs belong to this workbook. Reuse a colour across alignments and borders.
  const bodyFonts = new Map([['FF000000', body]])
  function bodyFont(color: string) {
    if (!validTransportColor(color)) throw new Error('请检查运输报告字体颜色。')
    const rgb = 'FF' + color.slice(1).toUpperCase()
    if (!bodyFonts.has(rgb)) bodyFonts.set(rgb, font(bodySize, false, rgb))
    return bodyFonts.get(rgb)!
  }
  function format(fontId: string, horizontal = 'center', borders = grid, wrap = false) {
    function create(fontId: string, borderId: string) {
      const { node, id } = register('cellXfs', 'xf', {
        xfId: '0', numFmtId: '0', fontId, fillId: '0', borderId,
        applyFont: '1', applyBorder: '1', applyAlignment: '1',
      })
      append(node, 'alignment', { horizontal, vertical: 'center', [wrap ? 'wrapText' : 'shrinkToFit']: '1' })
      return id
    }
    const ids = borders.map(borderId => create(fontId, borderId))
    const colored = new Map<string, string>()
    return (col: string, color?: string | null) => {
      const edge = col === 'M' ? 0 : col === 'S' ? 2 : 1
      const selected = color == null ? fontId : bodyFont(color)
      if (selected === fontId) return ids[edge]!
      const key = selected + ':' + edge
      if (!colored.has(key)) colored.set(key, create(selected, borders[edge]!))
      return colored.get(key)!
    }
  }
  const photoText = font(bodySize, true)
  return {
    title: format(font(16)), subtitle: format(font(14)), small: format(font(10)),
    left: format(body, 'left'), center: format(body), bottom: format(body, 'center', bottom),
    note: format(photoText, 'left', grid, true),
    caption: format(photoText, 'center', grid, true),
  }
}

export function transportWorkbook(form: ApplicationForm, parts: Unzipped, runtime: XmlRuntime) {
  const book = applicationBook(parts, runtime)
  const heading = book.compactCoverStrings()
  const style = transportStyles(book.styles)
  const { cover, names } = book
  const view = cover.querySelector('sheetView')!
  view.setAttribute('view', 'normal')
  view.setAttribute('zoomScale', '85')
  view.setAttribute('zoomScaleNormal', '85')
  const widths = cover.querySelector('cols')!
  const layout = transportLayout(form)
  const grid = sheetColumns(layout)
  // The bundled application ends at L but already specifies a width for M.
  widths.querySelector('col[min="13"]')?.remove()
  for (const [i, width] of grid.widths.entries()) {
    const index = String(13 + i)
    append(widths, 'col', { min: index, max: index, width: String(width), customWidth: '1' })
  }
  const data = cover.querySelector('sheetData')!
  const merges = cover.querySelector('mergeCells')!
  const rows = new Map(Array.from(data.children, r => [Number(r.getAttribute('r')), r]))
  let line = 0
  function row(used = true) {
    line++
    const r = rows.get(line) ?? append(data, 'row', { r: String(line), customHeight: '1', ht: '21' })
    r.setAttribute('spans', '1:' + (12 + grid.widths.length))
    // An inserted test row needs space even when it lands on a short cover spacer.
    if (used && Number(r.getAttribute('ht')) < 18) r.setAttribute('ht', '21')
    return r
  }
  const { columns, headings, titles } = transportGrid
  const grouped = new Set<string>()
  function merge(start: string, first: number, end: string, last: number) {
    const left = grid.tracks.get(start)!.names[0]!
    const right = grid.tracks.get(end)!.names.at(-1)!
    append(merges, 'mergeCell', { ref: left + first + ':' + right + last })
    for (let r = first; r <= last; r++) {
      for (const col of columns.slice(columns.indexOf(start), columns.indexOf(end) + 1)) grouped.add(col + r)
    }
  }
  type CellFormat = (edge: string, color?: string | null) => string
  function styledCell(parent: Element, name: string, format: CellFormat, color?: string | null) {
    const edge = name === 'M' ? 'M' : name === grid.lastColumn ? 'S' : ''
    return append(parent, 'c', { r: name + line, s: format(edge, color) })
  }
  function cell(parent: Element, col: string, format: CellFormat, content?: string | CoverLink,
    extra: string[] = [], colors: (string | null)[] = []) {
    const { cuts, names } = grid.tracks.get(col)!
    const values = [content, ...extra]
    let from = 0
    values.forEach((value, part) => {
      const to = cuts.indexOf((part + 1) / values.length, from + 1)
      if (to > from + 1 && !grouped.has(col + line)) {
        append(merges, 'mergeCell', { ref: names[from]! + line + ':' + names[to - 1]! + line })
      }
      for (let i = from; i < to; i++) {
        const c = styledCell(parent, names[i]!, format, colors[part])
        if (i === from && value !== undefined && value !== '') write(c, col, value)
      }
      from = to
    })
  }
  function writeText(c: Element, content: string) {
    c.setAttribute('t', 'inlineStr')
    const text = append(append(c, 'is'), 't')
    text.setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve')
    text.textContent = content
  }
  function write(c: Element, col: string, content: string | CoverLink) {
    if (line >= firstPhotoRow && 'OPQ'.includes(col) && typeof content === 'string') {
      if (!validTransportCount(content)) throw new Error('运输报告缺陷数量须为非负整数。')
      // Preserve leading zeros and identifiers beyond Excel's 15-digit precision.
      if (content.length <= 15 && String(Number(content)) === content) {
        append(c, 'v').textContent = content
        return
      }
    }
    if (typeof content === 'string') {
      writeText(c, content)
    } else {
      // Form values are always cached as text, never interpolated into formulas.
      const source = content.ref
      c.setAttribute('t', 'str')
      append(c, 'f').textContent = `IF(${source}="","",${source})`
      append(c, 'v').textContent = content.value
    }
  }
  // WPS draws merged borders from the underlying cells, including the far edge.
  function title(text: string, format: (col: string) => string) {
    const r = row()
    merge('M', line, 'S', line)
    for (const col of columns) cell(r, col, format, col === 'M' ? text : undefined)
  }

  // Match the application letterhead, including the two-row perimeter.
  merge('M', 1, 'S', 2)
  for (let i = 1; i <= 2; i++) {
    const r = row()
    const headerStyle = (col: string) => {
      const source = (col === 'M' ? 'A' : col === 'S' ? 'L' : 'B') + i
      return r.querySelector('c[r="' + source + '"]')!.getAttribute('s')!
    }
    for (const col of columns) cell(r, col, headerStyle, i === 1 && col === 'M' ? { ref: 'A1', value: heading } : undefined)
  }
  title(transportGrid.title, style.title)
  title(transportGrid.subtitle, style.subtitle)
  const english = row()
  merge('O', 5, 'Q', 5)
  headings.forEach((text, i) => cell(english, columns[i]!, i === 1 ? style.small : style.center, text))
  const chinese = row()
  titles.forEach((text, i) => cell(chinese, columns[i]!, i >= 2 && i <= 4 ? style.small : style.center, text))

  // Photos float over ordinary, editable grid cells in WPS.
  function emptyRow(format = style.center) {
    const r = row(false)
    for (const col of columns) cell(r, col, format)
  }
  function captionRows(captions: string[], span: number) {
    const slots = grid.captionSlots.get(captions.length)!
    for (const names of slots) {
      if (names.length > 1 || span > 1) {
        append(merges, 'mergeCell', { ref: names[0]! + (line + 1) + ':' + names.at(-1)! + (line + span) })
      }
    }
    for (let offset = 0; offset < span; offset++) {
      const r = row()
      for (const [i, names] of slots.entries()) {
        const text = captions[i]
        for (const name of names) {
          const c = styledCell(r, name, style.caption)
          if (!offset && name === names[0] && text) writeText(c, text)
        }
      }
    }
  }
  const { tests, coverEnd, end, captionRow, rowNumber } = layout
  const mergedCells = transportMergeCells(layout)
  function fillBefore(nextRow: number) {
    while (line + 1 < nextRow) {
      const note = layout.photoTextRows.find(n => n.row === line + 1)
      if (note && 'captions' in note) captionRows(note.captions, note.span)
      else if (note) {
        merge('M', note.row, 'S', note.row + note.span - 1)
        for (let offset = 0; offset < note.span; offset++) {
          const r = row()
          for (const col of columns) cell(r, col, style.note, !offset && col === 'M' ? note.text : undefined)
        }
      } else if (line + 1 === captionRow) title(transportGrid.caption, style.center)
      else emptyRow()
    }
  }
  for (const [index, test] of tests.entries()) {
    fillBefore(rowNumber(index))
    const item = row()
    test.values.forEach((_, i) => {
      const col = columns[i]!
      const format = col === 'M' || col === 'R' ? style.left : style.center
      const span = mergedCells.get(col + line)
      // Keep the perimeter styles without writing hidden values or formulas.
      if (span === null) return cell(item, col, format)
      if (span) merge(col, line, columns[i + span.colspan - 1]!, line + span.rowspan - 1)
      const { values, quantity, result, splits, colors } = tests[span?.sourceRow ?? index]!
      const value = values[i]
      if (typeof value !== 'string') throw new Error('请检查运输报告内容。')
      const link = col === 'N' ? quantity : col === 'S' ? result : undefined
      cell(item, col, format, link ?? value, splits[i], colors[i])
    })
  }
  // Include the photo caption even if the last inspection was removed.
  fillBefore(end)
  emptyRow(style.bottom)
  merges.setAttribute('count', String(merges.children.length))
  cover.querySelector('dimension')!.setAttribute('ref', 'A1:' + grid.lastColumn + Math.max(coverEnd + 2, end))
  const print = names.querySelector('definedName[name="_xlnm.Print_Area"][localSheetId="0"]')!
  print.textContent = '首页!$A$1:$' + grid.lastColumn + '$' + (end + 1)
  const setup = cover.querySelector('pageSetup')!
  setup.removeAttribute('scale')
  setup.setAttribute('paperSize', '8') // A3, both halves together
  setup.setAttribute('orientation', 'landscape')
  setup.setAttribute('fitToHeight', end > 50 ? '0' : '1')
  addTransportPhotos(parts, runtime, layout.strips, grid.widths, Array.from(data.children))
  return book.finish()
}
