import { testRows, validTransportColor, type ApplicationForm, type TransportColumn, type TransportRow } from './application'
import {
  atFooterButton, canDeleteTransportRow, footerAnchor, lowerAtButton, photoAnchor, upperAtButton, upperFooterAnchor,
  upperPhotoAnchor, transportColumns, transportStructure,
  type TransportArea, type TransportInsert, type TransportMerge,
} from './transportStructure'

export type TransportAction = 'right' | 'left' | 'down' | 'up' | 'split' | 'above' | 'below' | 'delete'

function trimColors(row: TransportRow, column: TransportColumn) {
  const colors = row.colors?.[column]
  if (!row.colors || !colors) return
  while (colors.at(-1) === null) colors.pop()
  if (!colors.length) delete row.colors[column]
  if (!Object.keys(row.colors).length) delete row.colors
}

function removeEmptyRow(form: ApplicationForm, key: string) {
  if (!form.transport) return
  if (!Object.keys(form.transport[key]!).length) delete form.transport[key]
  if (!Object.keys(form.transport).length) delete form.transport
}

// The caller supplies the visible value owner's key, including upward merges.
export function setTransportColor(form: ApplicationForm, key: string, column: TransportColumn, part: number, color?: string) {
  const row = form.transport?.[key]
  if (!canDeleteTransportRow(key) || !/^[M-S]$/.test(column) || !Number.isInteger(part)
    || part < 0 || part > (row?.splits?.[column]?.length ?? 0)) return
  if (color === undefined) {
    const colors = row?.colors?.[column]
    if (!row || !colors?.[part]) return
    colors[part] = null
    trimColors(row, column)
    removeEmptyRow(form, key)
    return
  }
  if (!validTransportColor(color)) return
  form.transport ??= {}
  const target = form.transport[key] ??= {}
  target.colors ??= {}
  const colors = target.colors[column] ??= []
  while (colors.length < part) colors.push(null)
  colors[part] = color
}

function setMerges(form: ApplicationForm, merges: TransportMerge[]) {
  if (merges.length) form.transportMerges = merges
  else delete form.transportMerges
}

function newRow(rows: TransportInsert[], after: string): TransportInsert {
  const used = new Set(rows.map(row => row.key))
  let id = 1
  while (used.has('extra:' + id)) id++
  return { key: 'extra:' + id, after }
}

export function addTransportRow(form: ApplicationForm, after: TransportArea) {
  const rows = form.transportRows ?? []
  const anchor = after === upperFooterAnchor ? upperAtButton : after === footerAnchor ? lowerAtButton : after
  const row = newRow(rows, anchor)
  if (atFooterButton(anchor) && !rows.some(item => atFooterButton(item.after))) row.fillsShortcut = true
  // Fill the inner slot before extending outwards, even on a report with existing outer rows.
  const fillSlot = (after === upperPhotoAnchor || after === photoAnchor)
    && !rows.some(item => item.after === after && item.fillsShortcut)
  if (fillSlot) row.fillsShortcut = true
  const prepend = fillSlot ? after === photoAnchor : after === upperPhotoAnchor || after === upperFooterAnchor
  form.transportRows = prepend ? [row, ...rows] : [...rows, row]
  return row.key
}

export function pickTransportItem(form: ApplicationForm, item: string) {
  const rows = form.transportRows ?? []
  const row = { ...newRow(rows, 'check'), item }
  form.transportRows = [...rows, row]
  // Appending a choice can interrupt a vertical merge into the next automatic test.
  if (form.transportMerges?.length) setMerges(form, transportStructure(form, testRows(form.testPlan).flat()).merges)
}

export function pickTransportDescription(form: ApplicationForm, key: string, part: number, text: string) {
  return fillTransportChoice(form, key, part, text, 'R')
}

export function pickTransportRowItem(form: ApplicationForm, key: string, part: number, text: string) {
  return fillTransportChoice(form, key, part, text, 'M')
}

// Item choices start in the selected manual row. Descriptions start one row below.
// Never cross an area boundary or overwrite existing values or generated titles.
function fillTransportChoice(form: ApplicationForm, key: string, part: number, text: string, column: 'M' | 'R') {
  const { keys, rows, spans, picked, boundaries } =
    transportStructure(form, testRows(form.testPlan).flat())
  const start = keys.indexOf(key)
  const extra = form.transport?.[key]?.splits?.[column]?.length ?? 0
  if (start < 0 || !Number.isInteger(part) || part < 0 || part > extra || !text.trim()) return
  const manual = (id: string) => id.startsWith('extra:') && !picked.has(id)
  if (column === 'M' && !manual(key)) return
  const limit = boundaries.find(i => i > start) ?? keys.length
  const col = transportColumns.indexOf(column)
  const covered = new Set<number>()
  for (const span of spans) {
    if (col < span.col || col >= span.col + span.colspan) continue
    for (let i = span.row; i < span.row + span.rowspan; i++) covered.add(i)
  }
  let target: string | undefined
  for (let i = column === 'M' ? start : start + 1; i < limit; i++) {
    if (i !== start && covered.has(i)) continue
    const id = keys[i]!
    if (column === 'M' && !manual(id)) continue
    const row = form.transport?.[id]
    const parts = row?.splits?.[column]
    // Reuse a matching part or divide a completely blank cell.
    if (parts && parts.length !== extra) continue
    if (!parts && row?.[column]?.trim()) continue
    if ((part ? parts?.[part - 1] : row?.[column])?.trim()) continue
    target = id
    break
  }
  if (!target) {
    const last = keys[limit - 1]!
    const after = rows.find(row => row.key === last)?.after ?? last
    const added = newRow(rows, after)
    if (column === 'M' && (after === upperFooterAnchor || after === upperPhotoAnchor)) added.extendDown = true
    form.transportRows = [...rows, added]
    target = added.key
  }
  form.transport ??= {}
  const row = form.transport[target] ??= {}
  if (extra) {
    row.splits ??= {}
    row.splits[column] ??= Array<string>(extra).fill('')
  }
  if (part) row.splits![column]![part - 1] = text
  else row[column] = text
  return target
}

export function restoreTransportCheck(form: ApplicationForm) {
  const remaining = form.transportOmitted?.filter(key => key !== 'check')
  if (remaining?.length) form.transportOmitted = remaining
  else delete form.transportOmitted
  if (form.transportMerges?.length) setMerges(form, transportStructure(form, testRows(form.testPlan).flat()).merges)
}

// A picked row survives an untick. Copy its measurements before the cover
// drops the unchecked test from the saved request.
export function preservePickedMeasurements(form: ApplicationForm, previous: number[]) {
  if (!form.transportPickMode || !form.transportRows?.some(row => row.item)
    || !previous.some(id => !form.items.includes(id))) return
  const { links, picked } = transportStructure({ ...form, items: previous }, testRows(form.testPlan).flat())
  for (const [key, test] of links) {
    if (!picked.has(key) || form.items.includes(test.id)) continue
    const quantity = form.samples[test.sample]
    const result = form.results[test.result]
    if (!quantity && !result) continue
    form.transport ??= {}
    const row = form.transport[key] ??= {}
    if (quantity) row.N = quantity
    if (result) row.S = result
  }
}

export function editTransport(form: ApplicationForm, key: string, col: number, action: TransportAction, part = 0): string {
  const plan = testRows(form.testPlan).flat()
  const { keys, rows, merges, spans, photoIndex, captionIndex, upperFooterIndex, boundaries } = transportStructure(form, plan)
  const index = keys.indexOf(key)
  const column = transportColumns[col] as TransportColumn
  const parts = form.transport?.[key]?.splits?.[column]
  if (index < 0 || !Number.isInteger(col) || col < 0 || col >= transportColumns.length
    || !Number.isInteger(part) || part < 0 || part > (parts?.length ?? 0)) {
    return '单元格已变动，请重新选择。'
  }
  const selected = spans.findIndex(span => index >= span.row && index < span.row + span.rowspan
    && col >= span.col && col < span.col + span.colspan)
  const origin = spans[selected] ?? { row: index, col, rowspan: 1, colspan: 1 }
  const others = merges.filter((_, i) => i !== selected)

  function insert(at: number, adjacent: string) {
    const preceding = keys.slice(0, at)
    const after = rows.find(row => row.key === adjacent)?.after
      ?? preceding.reverse().find(id => !id.startsWith('extra:')) ?? ''
    const added = newRow(rows, after)
    rows.splice(preceding.filter(id => id.startsWith('extra:')).length, 0, added)
    return added.key
  }

  // Validate both changes together before publishing an inserted row to the draft.
  function commit(next: TransportMerge[]) {
    const candidate = { ...form, transportRows: rows, transportMerges: next }
    if (transportStructure(candidate, plan).merges.length !== next.length) {
      return '合并会遮住已填写的内容，请先移走或清空其他单元格的数据。'
    }
    if (rows.length) form.transportRows = rows
    setMerges(form, next)
    return ''
  }

  if (action === 'split') {
    if (selected >= 0) {
      setMerges(form, others)
      return ''
    }
    form.transport ??= {}
    const line = form.transport[key] ??= {}
    line.splits ??= {}
    const values = line.splits[column] ??= []
    values.splice(part, 0, '')
    const colors = line.colors?.[column]
    if (colors && colors.length > part + 1) colors.splice(part + 1, 0, null)
    return ''
  }

  if (action === 'above' || action === 'below' || action === 'delete') {
    if (action === 'delete') {
      if (!canDeleteTransportRow(key)) return '此项目由申请单控制。'
      const target = rows.findIndex(row => row.key === key)
      if (target >= 0) {
        const removed = rows.splice(target, 1)[0]!
        if (removed.fillsShortcut && atFooterButton(removed.after)) {
          const adjacent = [rows[target], rows[target - 1]].find(row => row && atFooterButton(row.after))
          if (adjacent) adjacent.fillsShortcut = true
        }
      } else form.transportOmitted = [...(form.transportOmitted ?? []), key]
      if (form.transport) {
        delete form.transport[key]
        if (!Object.keys(form.transport).length) delete form.transport
      }
    } else {
      const insertAt = action === 'above' ? origin.row : origin.row + origin.rowspan
      insert(insertAt, keys[action === 'above' ? insertAt : insertAt - 1]!)
    }
    if (rows.length) form.transportRows = rows
    else delete form.transportRows
    // Inserting through a vertical merge must not swallow the new row.
    setMerges(form, transportStructure({ ...form, transportMerges: merges }, plan).merges)
    return ''
  }

  if (parts?.length) {
    const remove = action === 'left' ? part - 1 : action === 'right' ? part : -1
    if (remove < 0 || remove >= parts.length) return '请先将同一格内的分栏合并。'
    if (parts[remove]!.trim()) return '右侧分栏已填写，请先移走或清空内容。'
    parts.splice(remove, 1)
    const line = form.transport![key]!
    line.colors?.[column]?.splice(remove + 1, 1)
    trimColors(line, column)
    if (!parts.length) delete line.splits![column]
    if (!Object.keys(line.splits!).length) delete line.splits
    removeEmptyRow(form, key)
    return ''
  }

  const top = origin.row - Number(action === 'up')
  const bottom = origin.row + origin.rowspan - 1 + Number(action === 'down')
  const left = origin.col - Number(action === 'left')
  const right = origin.col + origin.colspan - 1 + Number(action === 'right')
  const source = merges[selected]?.source
  // Grow the test area inwards, never merging a heading or a footer shortcut.
  const growUp = action === 'up' && origin.row === captionIndex
  const growDown = action === 'down' && origin.row + origin.rowspan === upperFooterIndex
  if (origin.row >= captionIndex && origin.row < upperFooterIndex && (growUp || growDown)) {
    const range = keys.slice(origin.row, origin.row + origin.rowspan)
    const owner = source ?? range[0]!
    if (growUp) range.unshift(insert(origin.row, range[0]!))
    else range.push(insert(upperFooterIndex, range[range.length - 1]!))
    return commit([...others, {
      rows: range, start: transportColumns[left] as TransportColumn, end: transportColumns[right] as TransportColumn,
      ...(owner !== range[0] && { source: owner }),
    }])
  }
  if (top < 0 || bottom >= keys.length || left < 0 || right >= transportColumns.length) {
    return '该方向没有相邻的可合并单元格。'
  }
  if (top < photoIndex && bottom >= photoIndex) return '不能跨过图片区按钮合并。'
  if (top < captionIndex && bottom >= captionIndex) return '不能跨过包装产品图标题合并。'
  if (top < upperFooterIndex && bottom >= upperFooterIndex) return '不能跨过空白区域合并。'
  if (boundaries.some(i => top < i && bottom >= i)) return '不能跨过表尾按钮合并。'
  if (spans.some((span, i) => i !== selected && span.row <= bottom && span.row + span.rowspan > top
    && span.col <= right && span.col + span.colspan > left)) {
    return '相邻单元格已合并，请先拆分后再试。'
  }
  if (keys.slice(top, bottom + 1).some(id => Object.keys(form.transport?.[id]?.splits ?? {})
    .some(c => transportColumns.indexOf(c) >= left && transportColumns.indexOf(c) <= right))) {
    return '相邻单元格已拆分，请先合并其中的分栏。'
  }
  return commit([...others, {
    rows: keys.slice(top, bottom + 1),
    start: transportColumns[left] as TransportColumn,
    end: transportColumns[right] as TransportColumn,
    ...(source && action !== 'left' && { source }),
  }])
}
