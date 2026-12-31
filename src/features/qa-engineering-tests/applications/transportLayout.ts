import { currentApplication, extraRows, testGroups, testRows, transportChecks, type ApplicationForm, type TransportColumn } from './application'
import { atFooterButton, footerAnchor, photoAnchor, upperFooterAnchor, upperPhotoAnchor, transportColumns, transportStructure, transportWidth, transportWidths, type TransportSpan } from './transportStructure'
import { photosPerStrip } from './transportPhotos'
import { stripBaseRows, stripRows } from './photoPlacement'

export type { TransportSpan }

// The record preview and WPS export share the same M:S grid and selected tests.
export const transportGrid = {
  columns: transportColumns,
  photoRows: 9,
  widths: transportWidths,
  title: 'Q.A Test Report (Attached Page)',
  subtitle: 'Q.A测试报告附件页（运输报告）',
  headings: ['Testing Item', 'Sample Size', 'Defect Class（缺陷分类）', '', '', 'Description', 'Result'],
  titles: ['测试项目', '样板数', 'Cri极严重', 'Maj严重', 'Min轻微', '描述', '结果'],
  caption: '包装产品图',
} as const

export const firstPhotoRow = 7
export { transportWidth }

export type CoverLink = { ref: string; value: string }
type TestLine = {
  key: string
  name: string
  sampleKey?: string
  resultKey?: string
  quantity?: CoverLink
  result?: CoverLink
  values: string[]
  splits: string[][]
  colors: (string | null)[][]
}

// Allow the editor to scroll before the drop-down and menu cover a split input.
function editorTracks(tests: TestLine[]) {
  const widths = [270, 104, 78, 78, 78, 108, 74]
  const fieldWidths = [140, 84, 60, 60, 70, 108, 74]
  for (const test of tests) {
    test.splits.forEach((parts, i) => {
      widths[i] = Math.max(widths[i]!, (parts.length + 1) * fieldWidths[i]!)
    })
  }
  const columns = widths.map((width, i) => {
    if (i === 0) return `minmax(${width}px, 298px)`
    if (i === 5) return `minmax(${width}px, 1fr)`
    if (i === 6) return `minmax(${width}px, 90px)`
    return width + 'px'
  })
  const actionWidth = 84
  return { columns: columns.join(' '), actionWidth, minWidth: widths.reduce((sum, n) => sum + n, actionWidth) }
}

export function transportLayout(form: ApplicationForm) {
  const current = currentApplication(form)
  const { keys, links, picked, spans, rows, photoIndex, captionIndex, upperFooterIndex, footerIndex, legacyUpper, legacyLower, boundaries } =
    transportStructure(current, testRows(current.testPlan).flat())
  const coverEnd = 50 + extraRows(current.testPlan)
  const photos = current.transportPhotos ?? []
  // At the test item font size the narrowest grid fits roughly 72 half-width characters.
  function noteLines(text: string, slots = 1) {
    const width = Math.floor(72 / slots)
    return text.split(/\r\n?|\n/).reduce((total, line) =>
      total + Math.max(1, Math.ceil(line.replace(/[^\x00-\x7f]/g, 'xx').length / width)), 0)
  }
  const photoCaptions: { row: number; span: number; captions: string[] }[] = []
  // Later batches can put a first-group photo after a second-group photo in storage.
  // Keep the original indices for removal and workbook drawing relationships.
  function photoStrips(group: 1 | 2, start: number) {
    const indices = photos.flatMap((photo, i) => (photo.group ?? 1) === group ? [i] : [])
    const strips = []
    let row = start
    for (let i = 0; i < indices.length; i += photosPerStrip) {
      const positions = indices.slice(i, i + photosPerStrip)
      const images = positions.map(index => photos[index]!)
      const baseRows = stripBaseRows(images, transportWidth)
      const rows = stripRows(images, transportWidth, baseRows)
      strips.push({ group, row, rows, baseRows, indices: positions, photos: images })
      row += rows
      const captions = images.map(image => image.caption?.trim() ?? '')
      if (captions.some(Boolean)) {
        const span = Math.max(...captions.map(text => noteLines(text, captions.length)))
        photoCaptions.push({ row, span, captions })
        row += span
      }
    }
    return { strips, nextRow: row }
  }
  const upperPhotos = photoStrips(1, firstPhotoRow)
  function photoNote(group: 1 | 2, row: number) {
    const content = current.transportPhotoNotes?.[group]
    if (!content || !photos.some(photo => (photo.group ?? 1) === group)) return
    const text = (group === 1 ? '第一组备注：' : '第二组备注：') + content
    return { group, row, text, span: Math.min(noteLines(text), 400) }
  }
  const upperNote = photoNote(1, upperPhotos.nextRow)
  // Picking another item moves the shortcuts down instead of pushing the
  // previously filled row up. The first remaining row always anchors the group.
  function extension(after: string) {
    return rows.filter(row => row.after === after).slice(1).filter(row => row.extendDown).length
  }
  // Only entries beyond the two shortcut rows consume additional space.
  const above = photoIndex - Number(rows.some(row => row.after === upperPhotoAnchor && row.fillsShortcut))
  const lowerSlot = rows.some(row => row.after === photoAnchor && row.fillsShortcut)
  const upperPhotoButtonRow = Math.max(firstPhotoRow + transportGrid.photoRows - 2 + extension(upperPhotoAnchor),
    upperPhotos.nextRow + (upperNote?.span ?? 0) + above)
  const lowerPhotoButtonRow = upperPhotoButtonRow + 1
  const lowerPhotoStart = lowerPhotoButtonRow + Number(!lowerSlot)
  const captionRow = lowerPhotoStart + captionIndex - photoIndex
  const bodyEnd = captionRow + upperFooterIndex - captionIndex
  // Keep legacy rows at their saved positions until the new block actually reaches them.
  const legacyAbove = legacyLower - legacyUpper
  const legacyBelow = keys.length - legacyLower
  const oldStart = Math.max(coverEnd + extension(upperFooterAnchor) - 4 - legacyAbove, bodyEnd + 5)
  const hasLegacy = legacyUpper < keys.length
  const target = hasLegacy ? Math.min(captionRow + 21, oldStart - 1) : captionRow + 21
  // Both arrows start on the same row. Keep that first entry pinned as the block grows.
  const slot = rows.find(row => atFooterButton(row.after) && row.fillsShortcut)
  const before = slot ? keys.indexOf(slot.key) - upperFooterIndex : 0
  const footerButtonRow = Math.max(target, bodyEnd + 2 + before)
  const upperFooterStart = footerButtonRow - before
  const footerStart = upperFooterStart + footerIndex - upperFooterIndex
  const blockEnd = footerStart + legacyUpper - footerIndex - 1
  const legacyStart = Math.max(oldStart, blockEnd + 1)
  const legacyBottom = legacyStart + legacyAbove + 2
  const footerEnd = hasLegacy ? legacyBottom + legacyBelow - 1 : blockEnd
  // Each shortcut owns a half-open range of editable row indices.
  const shortcuts = [
    { area: upperPhotoAnchor, buttonRow: upperPhotoButtonRow, start: 0, limit: photoIndex, above: true },
    { area: photoAnchor, buttonRow: lowerPhotoButtonRow, start: photoIndex, limit: captionIndex, above: false },
    { area: upperFooterAnchor, buttonRow: footerButtonRow, start: upperFooterIndex, limit: footerIndex, above: true },
    { area: footerAnchor, buttonRow: footerButtonRow, start: footerIndex, limit: legacyUpper, above: false },
  ] as const
  function rowNumber(index: number) {
    if (index >= legacyLower) return legacyBottom + index - legacyLower
    if (index >= legacyUpper) return legacyStart + index - legacyUpper
    if (index >= upperFooterIndex) return upperFooterStart + index - upperFooterIndex
    if (index < photoIndex) return upperPhotoButtonRow - above + index
    return lowerPhotoStart + index - photoIndex + Number(index >= captionIndex)
  }
  // The footer arrows sit outside the grid. Only actual rows, including tests
  // added with those arrows, need to precede the second group.
  const lowerStart = 1 + (keys.length > upperFooterIndex ? rowNumber(keys.length - 1) : bodyEnd)
  const lowerPhotos = photoStrips(2, lowerStart)
  const lowerNote = photoNote(2, lowerPhotos.nextRow)
  const photoNotes = [upperNote, lowerNote].filter(note => note !== undefined)
  const photoTextRows = [...photoNotes, ...photoCaptions]
  const strips = [...upperPhotos.strips, ...lowerPhotos.strips]
  const end = Math.max(coverEnd, bodyEnd + legacyAbove + legacyBelow + 9, footerButtonRow + 1,
    footerEnd + 1, lowerPhotos.nextRow + (lowerNote?.span ?? 0))

  function line(test: Omit<TestLine, 'values' | 'splits' | 'colors'>): TestLine {
    const row = current.transport?.[test.key]
    return {
      ...test,
      splits: Array.from(transportColumns, col => row?.splits?.[col as TransportColumn] ?? []),
      colors: Array.from(transportColumns, col => row?.colors?.[col as TransportColumn] ?? []),
      values: [
        row?.M?.trim() ? row.M : test.name,
        test.quantity?.value ?? row?.N ?? '',
        row?.O ?? '', row?.P ?? '', row?.Q ?? '', row?.R ?? '',
        test.result?.value ?? row?.S ?? '',
      ],
    }
  }
  const tests = keys.map(key => {
    const t = links.get(key)
    if (!t) return line({ key, name: picked.get(key) ?? transportChecks[key as keyof typeof transportChecks] ?? '' })
    const item = t.other ? current[t.other].trim() || t.label
      : t.id === 31 ? '运输（震箱）Vibration Test'
      : t.id === 32 ? '掷箱（投箱）Carton Drop' : t.caption
    const name = t.side === 0 ? testGroups[0].title + '　' + item : item
    return line({
      key,
      name: picked.get(key) ?? (name.length <= 32767 ? name : item),
      sampleKey: t.sample, resultKey: t.result,
      quantity: { ref: t.sampleRef, value: current.samples[t.sample] ?? '' },
      result: { ref: t.resultRef, value: current.results[t.result] ?? '' },
    })
  })
  return {
    strips, photoNotes, photoTextRows, tests, editor: editorTracks(tests), coverEnd, end, merges: spans, captionIndex, captionRow, bodyEnd, rowNumber, shortcuts,
    upperFooterIndex, upperFooterStart, footerIndex, footerStart, footerEnd, footerButtonRow, boundaries,
  }
}

// The upper-left cell displays the value. Covered cells keep their borders in
// XLSX, while the on-screen grid skips them entirely.
export function transportMergeCells({ merges, rowNumber }: ReturnType<typeof transportLayout>) {
  const cells = new Map<string, TransportSpan | null>()
  for (const merge of merges) {
    for (let y = 0; y < merge.rowspan; y++) {
      for (let x = 0; x < merge.colspan; x++) {
        const ref = transportColumns[merge.col + x] + String(rowNumber(merge.row + y))
        cells.set(ref, x || y ? null : merge)
      }
    }
  }
  return cells
}
