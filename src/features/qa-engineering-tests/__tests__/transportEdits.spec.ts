import { expect, it } from 'vitest'
import { applicationSnapshot, blankApplication, isApplication } from '../applications/application'
import { changeTest } from '../applications/testPlan'
import { addTransportRow, editTransport, pickTransportDescription, pickTransportRowItem } from '../applications/transportEdits'
import { transportLayout, transportMergeCells } from '../applications/transportLayout'

function draft() {
  const form = blankApplication('2026-12-29')
  form.description = '运输报告'
  form.items = [31, 32, 36]
  return form
}

it('skips occupied and merged items, keeps adjacent measurements and stays in the same section', () => {
  const form = draft()
  const [start, occupied, merged, next] = Array.from({ length: 4 }, () => addTransportRow(form, 'photo')) as [string, string, string, string]
  form.transport = { [occupied]: { M: '已填' }, [next]: { N: '5', S: 'ACC' } }
  expect(editTransport(form, merged, 0, 'right')).toBe('')
  expect(pickTransportRowItem(form, start, 0, '首项')).toBe(start)
  expect(pickTransportRowItem(form, start, 0, '次项')).toBe(next)
  expect(form.transport[next]).toEqual({ M: '次项', N: '5', S: 'ACC' })
  expect(form.transport[occupied]?.M).toBe('已填')
  expect(form.transport[merged]).toBeUndefined()
  expect(editTransport(form, next, 0, 'split')).toBe('')
  pickTransportRowItem(form, next, 1, '右侧一')
  pickTransportRowItem(form, next, 1, '右侧二')
  const layout = transportLayout(applicationSnapshot(form))
  expect(layout.captionIndex).toBe(5)
  expect(layout.tests.slice(3, 5).map(row => row.splits[0])).toEqual([['右侧一'], ['右侧二']])
  expect(layout.tests[5]?.name).toBe('测试前检查')
})

it('skips occupied and merged descriptions and only extends the picker’s own section', () => {
  const form = draft()
  form.items = []
  const footer = addTransportRow(form, 'footerAbove')
  form.transport = { check: { R: '原描述' }, size: { R: '尺寸' } }
  expect(editTransport(form, 'weight', 4, 'right')).toBe('')
  const key = pickTransportDescription(form, 'check', 0, '新增')
  expect(key).toBe('extra:2')
  expect(pickTransportDescription(form, 'check', 0, '再新增')).toBe('extra:3')
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  expect(transportLayout(saved).tests.map(row => row.values[5])).toEqual(['原描述', '尺寸', '', '新增', '再新增', ''])
  expect(transportMergeCells(transportLayout(saved)).get('R19')).toBeNull()
  expect(transportLayout(saved).tests.at(-1)?.key).toBe(footer)
})

it('appends in the matching split column and preserves its neighbours even when the source is empty', () => {
  const form = draft()
  form.transportPickMode = true
  expect(editTransport(form, 'check', 5, 'split')).toBe('')
  expect(pickTransportDescription(form, 'check', 1, '右一')).toBe('extra:1')
  expect(pickTransportDescription(form, 'check', 1, '右二')).toBe('extra:2')
  expect(pickTransportDescription(form, 'check', 0, '左一')).toBe('extra:1')
  expect(pickTransportDescription(form, 'check', 0, '左二')).toBe('extra:2')
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  expect(transportLayout(saved).tests.map(row => [row.values[5], ...row.splits[5]!]))
    .toEqual([['', ''], ['左一', '右一'], ['左二', '右二']])
})

it('keeps inserted rows on their respective sides of the photo caption across save, reorder and deletion', () => {
  const form = draft()
  expect(editTransport(form, 'check', 0, 'above')).toBe('')
  addTransportRow(form, 'photo')
  expect(editTransport(form, 'extra:2', 0, 'below')).toBe('')
  form.transport = { 'extra:1': { M: '下方' }, 'extra:2': { M: '上方' } }
  expect(editTransport(form, 'extra:3', 2, 'down')).not.toBe('')
  const extended = { ...form }
  expect(editTransport(extended, 'extra:1', 2, 'up')).toBe('')
  const above = transportLayout(extended)
  expect(above.captionRow).toBe(17)
  expect(transportMergeCells(above).get('O18')).toMatchObject({ rowspan: 2 })
  expect(transportMergeCells(above).has('O17')).toBe(false)
  expect(editTransport(form, 'extra:2', 2, 'down')).toBe('')
  form.items = [31]
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const layout = transportLayout(saved)
  const { tests, captionIndex } = layout
  expect(captionIndex).toBe(2)
  expect(tests.slice(0, 4).map(row => row.values[0])).toEqual(['上方', '', '下方', '测试前检查'])
  expect(transportMergeCells(layout).get('O16')).toBeNull()
  expect(editTransport(form, 'extra:2', 0, 'delete')).toBe('')
  expect(editTransport(form, 'extra:3', 0, 'delete')).toBe('')
  expect(transportLayout(form).captionIndex).toBe(0)
  expect(transportLayout(form).tests[0]?.values[0]).toBe('下方')
  expect(transportLayout(saved).captionIndex).toBe(2)
})

it('keeps upward and downward photo entries in consecutive rows through save and deletion', () => {
  const form = draft()
  const first = addTransportRow(form, 'photoAbove')
  expect(transportLayout(form).rowNumber(0)).toBe(14)
  const lower = addTransportRow(form, 'photo')
  const second = addTransportRow(form, 'photoAbove')
  form.transport = { [first]: { M: '第一次' }, [second]: { M: '第二次' }, [lower]: { M: '下方' } }
  expect(editTransport(form, first, 2, 'down')).not.toBe('')
  expect(editTransport(form, lower, 2, 'up')).not.toBe('')
  expect(isApplication({ ...form, transportMerges: [{ rows: [first, lower], start: 'O', end: 'O' }] })).toBe(false)
  expect(editTransport(form, second, 2, 'down')).toBe('')
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const layout = transportLayout(saved)
  expect(layout.tests.slice(0, 4).map((test, i) => [layout.rowNumber(i), test.values[0]]))
    .toEqual([[13, '第二次'], [14, '第一次'], [15, '下方'], [17, '测试前检查']])
  expect(transportMergeCells(layout).get('O14')).toBeNull()
  expect(editTransport(form, second, 2, 'delete')).toBe('')
  expect(form.transportMerges).toBeUndefined()
  expect(editTransport(form, lower, 0, 'delete')).toBe('')
  const remaining = transportLayout(applicationSnapshot(form))
  expect(remaining.tests.slice(0, 2).map((test, i) => [remaining.rowNumber(i), test.key]))
    .toEqual([[14, first], [17, 'check']])
})

it('uses the first eight blank photo rows before shifting the lower entries past the headings', () => {
  const form = draft()
  const lower = addTransportRow(form, 'photo')
  const upper: string[] = []
  for (let i = 1; i <= 9; i++) {
    upper.unshift(addTransportRow(form, 'photoAbove'))
    const layout = transportLayout(form)
    expect(layout.tests.slice(0, i + 1).map(test => test.key)).toEqual([...upper, lower])
    expect(layout.rowNumber(0)).toBe(Math.max(7, 15 - i))
    expect(layout.rowNumber(i)).toBe(i <= 8 ? 15 : 16)
    expect(layout.rowNumber(i + 1)).toBe(i <= 8 ? 17 : 18)
  }
  expect(editTransport(form, upper[0]!, 0, 'delete')).toBe('')
  expect(transportLayout(form).rowNumber(8)).toBe(15)
})

it('fills the two unused slots in a legacy report without moving its outer rows', () => {
  const form = draft()
  form.transportRows = [{ key: 'extra:1', after: 'photoAbove' }, { key: 'extra:2', after: 'photo' }]
  form.transport = { 'extra:1': { M: '原上行' }, 'extra:2': { M: '原下行' } }
  const positions = () => {
    const saved = applicationSnapshot(form)
    expect(isApplication(saved)).toBe(true)
    const layout = transportLayout(saved)
    return layout.tests.slice(0, layout.captionIndex).map((test, i) => [layout.rowNumber(i), test.values[0]])
  }
  expect(positions()).toEqual([[13, '原上行'], [16, '原下行']])
  const up = addTransportRow(form, 'photoAbove')
  const down = addTransportRow(form, 'photo')
  form.transport[up] = { M: '补上行' }
  form.transport[down] = { M: '补下行' }
  expect(positions()).toEqual([[13, '原上行'], [14, '补上行'], [15, '补下行'], [16, '原下行']])
  expect(editTransport(form, up, 0, 'delete')).toBe('')
  expect(positions()).toEqual([[13, '原上行'], [15, '补下行'], [16, '原下行']])
  addTransportRow(form, 'photoAbove')
  expect(positions()[1]).toEqual([14, ''])
  expect(isApplication({ ...form, transportRows: [{ key: 'extra:1', after: 'footer', fillsShortcut: true }] })).toBe(false)
})

it('keeps footer entries together below the blank area through insertion, extension and deletion', () => {
  const form = draft()
  const first = addTransportRow(form, 'footer')
  form.transport = { [first]: { M: '补充说明' } }
  expect(editTransport(form, first, 2, 'up')).toContain('空白区域')
  const extended = { ...form }
  expect(editTransport(extended, 'test:32', 2, 'down')).toBe('')
  expect(extended.transportMerges?.[0]?.rows).toEqual(['test:32', 'extra:2'])
  expect(transportLayout(extended).footerStart).toBe(37)
  expect(editTransport(form, first, 2, 'above')).toBe('')
  expect(editTransport(form, first, 2, 'below')).toBe('')
  expect(editTransport(form, first, 2, 'down')).toBe('')
  form.items = [31]
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const layout = transportLayout(saved)
  expect(layout.tests.slice(-3).map(t => t.key)).toEqual(['extra:2', first, 'extra:3'])
  expect(layout.footerStart).toBe(36)
  expect(transportMergeCells(layout).get('O38')).toBeNull()
  expect(editTransport(form, first, 2, 'delete')).toBe('')
  expect(form.transportMerges).toBeUndefined()
  for (let n = 0; n < 25; n++) addTransportRow(form, 'footer')
  const long = transportLayout(applicationSnapshot(form))
  expect(long.end).toBeGreaterThan(long.coverEnd)
  expect(long.rowNumber(long.footerIndex)).toBeGreaterThan(long.rowNumber(long.footerIndex - 1) + 1)
  expect(long.footerButtonRow).toBe(37)
  expect(long.rowNumber(long.footerIndex)).toBe(36)
  expect(long.rowNumber(long.tests.length - 1)).toBe(62)
  expect(long.end).toBe(63)
})

it('prepends above the footer shortcuts and keeps edits on their own side after saving', () => {
  const form = draft()
  const first = addTransportRow(form, 'footerAbove')
  const initial = transportLayout(form)
  expect(initial.rowNumber(initial.tests.length - 1)).toBe(37)
  const lower = addTransportRow(form, 'footer')
  const second = addTransportRow(form, 'footerAbove')
  form.transport = { [first]: { M: '第一次' }, [second]: { M: '第二次' }, [lower]: { M: '下方' } }
  expect(editTransport(form, second, 2, 'up')).not.toBe('')
  expect(editTransport(form, first, 2, 'down')).not.toBe('')
  expect(editTransport(form, lower, 2, 'up')).not.toBe('')
  expect(isApplication({ ...form, transportMerges: [{ rows: [first, lower], start: 'O', end: 'O' }] })).toBe(false)
  expect(editTransport(form, first, 2, 'below')).toBe('')
  const inserted = transportLayout(form)
  expect(inserted.tests.slice(-4).map(test => test.key)).toEqual([second, first, 'extra:4', lower])
  expect(inserted.rowNumber(inserted.tests.length - 2)).toBe(38)
  expect(editTransport(form, 'extra:4', 2, 'delete')).toBe('')
  expect(editTransport(form, second, 2, 'down')).toBe('')
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const layout = transportLayout(saved)
  expect(layout.tests.map((test, i) => [layout.rowNumber(i), test.values[0]]).slice(-3))
    .toEqual([[36, '第二次'], [37, '第一次'], [38, '下方']])
  expect(transportMergeCells(layout).get('O37')).toBeNull()
})

it('extends the footer when upward additions exhaust the gap above the shortcuts', () => {
  const form = draft()
  const lower = addTransportRow(form, 'footer')
  const upper = Array.from({ length: 30 }, () => addTransportRow(form, 'footerAbove'))
  const layout = transportLayout(applicationSnapshot(form))
  expect(layout.tests.slice(-31).map(test => test.key)).toEqual([...upper.reverse(), lower])
  const rows = layout.tests.map((_, i) => layout.rowNumber(i))
  expect(rows.at(-31)!).toBeGreaterThan(rows.at(-32)! + 1)
  expect(rows.at(-2)).toBe(layout.footerButtonRow - 1)
  expect(rows.at(-1)).toBe(layout.footerButtonRow)
  expect(layout.end).toBeGreaterThan(rows.at(-1)!)
})

it('anchors the footer below an expanded test area before adding any footer entries', () => {
  const form = draft()
  for (let i = 0; i < 30; i++) addTransportRow(form, 'photo')
  const { footerButtonRow } = transportLayout(form)
  expect(footerButtonRow).toBeGreaterThan(47)
  for (let i = 1; i <= 4; i++) {
    addTransportRow(form, 'footer')
    const layout = transportLayout(form)
    expect(layout.footerButtonRow).toBe(footerButtonRow)
    expect(layout.rowNumber(layout.footerIndex)).toBe(footerButtonRow)
    expect(layout.rowNumber(layout.tests.length - 1)).toBe(footerButtonRow + i - 1)
    expect(layout.end).toBeGreaterThan(footerButtonRow + i - 1)
  }
})

it('starts on the visible footer line in either direction without disturbing old report rows', () => {
  for (const first of ['footer', 'footerAbove'] as const) {
    const form = draft()
    form.transportRows = [{ key: 'extra:1', after: 'footerAbove' }, { key: 'extra:2', after: 'footer' }]
    form.transport = { 'extra:1': { M: '原上行' }, 'extra:2': { M: '原下行' } }
    const positions = () => {
      const saved = applicationSnapshot(form)
      expect(isApplication(saved)).toBe(true)
      const layout = transportLayout(saved)
      return layout.tests.map((test, i) => [layout.rowNumber(i), test.values[0]]).slice(layout.upperFooterIndex)
    }
    expect(positions()).toEqual([[45, '原上行'], [48, '原下行']])
    const center = addTransportRow(form, first)
    form.transport[center] = { M: '起点' }
    expect(positions()).toEqual([[37, '起点'], [45, '原上行'], [48, '原下行']])
    addTransportRow(form, 'footerAbove')
    addTransportRow(form, 'footer')
    expect(positions()).toEqual([[36, ''], [37, '起点'], [38, ''], [45, '原上行'], [48, '原下行']])
    expect(editTransport(form, center, 0, 'delete')).toBe('')
    expect(positions()).toEqual([[36, ''], [37, ''], [45, '原上行'], [48, '原下行']])
  }
})

it('extends and splits a rectangle from any side without replacing typed values', () => {
  const form = draft()
  expect(editTransport(form, 'size', 3, 'left')).toBe('')
  expect(editTransport(form, 'size', 2, 'up')).toBe('')
  expect(editTransport(form, 'check', 2, 'right')).toBe('')
  expect(editTransport(form, 'check', 2, 'down')).toBe('')
  const span = { row: 0, col: 2, rowspan: 3, colspan: 3 }
  const layout = transportLayout(form)
  expect(layout.merges).toEqual([span])
  const cells = transportMergeCells(layout)
  expect(cells.get('O17')).toEqual(span)
  expect(cells.size).toBe(9)
  expect(cells.get('Q19')).toBeNull()
  expect(cells.has('R19')).toBe(false)
  expect(editTransport(form, 'check', 2, 'up')).toBe('')
  expect(transportLayout(form).merges).toEqual([{ ...span, rowspan: 4, sourceRow: 1 }])
  expect(editTransport(form, 'size', 5, 'left')).not.toBe('')
  expect(editTransport(form, 'weight', 4, 'split')).toBe('')
  expect(form.transportMerges).toBeUndefined()
  form.transport = { check: { Q: '0' }, size: { M: '本单外箱' } }
  expect(editTransport(form, 'check', 3, 'right')).not.toBe('')
  expect(editTransport(form, 'check', 0, 'down')).not.toBe('')
  expect(form.transport).toEqual({ check: { Q: '0' }, size: { M: '本单外箱' } })
  form.testPlan = [[38], [45]]
  form.items = [38, 45]
  form.safetyOtherText = '客户要求检查'
  form.otherText = '装箱检查'
  expect(editTransport(form, 'weight', 0, 'down')).not.toBe('')
  expect(editTransport(form, 'test:38', 0, 'down')).not.toBe('')
})

it('keeps independent values and row order across insertion, deselection, save and deletion', () => {
  const form = draft()
  expect(editTransport(form, 'check', 0, 'above')).toBe('')
  expect(editTransport(form, 'test:31', 0, 'below')).toBe('')
  expect(editTransport(form, 'extra:2', 0, 'above')).toBe('')
  form.transport = { 'extra:2': { M: '箱面检查', N: '2CTN', Q: '1', R: '外壳磨损', S: 'Rej' } }
  expect(editTransport(form, 'extra:2', 2, 'right')).toBe('')
  form.items = [32]
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  expect(transportLayout(saved).tests.map(test => test.key)).toEqual([
    'extra:1', 'check', 'size', 'weight', 'extra:3', 'extra:2', 'test:32',
  ])
  expect(editTransport(form, 'weight', 1, 'delete')).toBe('')
  expect(transportLayout(form).tests.map(t => t.key)).not.toContain('weight')
  expect(editTransport(form, 'extra:2', 1, 'delete')).toBe('')
  expect(form.transportMerges).toBeUndefined()
  expect(form.transport).toBeUndefined()
  expect(transportLayout(saved).tests[5]?.values).toEqual(['箱面检查', '2CTN', '', '', '1', '外壳磨损', 'Rej'])
  expect(transportLayout(saved).merges).toEqual([{ row: 5, col: 2, rowspan: 1, colspan: 2 }])
  saved.description = '无需运输报告'
  const omitted = applicationSnapshot(saved)
  expect([omitted.transport, omitted.transportRows, omitted.transportMerges]).toEqual([undefined, undefined, undefined])
})

it('reveals linked quantities and results and detaches structure when a test ID is reused', () => {
  const form = draft()
  expect(editTransport(form, 'test:31', 0, 'right')).toBe('')
  expect(editTransport(form, 'test:31', 5, 'right')).toBe('')
  form.samples.K21 = '3pcs'
  form.results.L21 = 'ACC'
  expect(transportLayout(form).merges).toEqual([])
  expect(applicationSnapshot(form).transportMerges).toBeUndefined()
  expect(editTransport(form, 'test:31', 0, 'right')).not.toBe('')
  expect(editTransport(form, 'test:31', 5, 'right')).not.toBe('')
  expect(changeTest(form, 1, '添加', 0, '包装检查')).toBe('')
  expect(editTransport(form, 'test:65', 0, 'below')).toBe('')
  expect(editTransport(form, 'test:65', 2, 'right')).toBe('')
  expect(changeTest(form, 1, '替换', 65, '温度检查')).toBe('')
  expect(form.transportMerges).toBeUndefined()
  expect(form.transportRows).toEqual([{ key: 'extra:1', after: 'test:36' }])
  expect(isApplication(form)).toBe(true)
})

it('grows either edge of a single inspection row, keeping its picker and contents through a split', () => {
  const form = draft()
  form.transportPickMode = true
  form.items = []
  form.transport = { check: { R: '外箱完好' } }
  expect(editTransport(form, 'check', 0, 'up')).toBe('')
  expect(editTransport(form, 'extra:1', 0, 'up')).toBe('')
  expect(editTransport(form, 'extra:2', 0, 'down')).toBe('')
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  expect(transportLayout(saved).merges).toEqual([{ row: 0, col: 0, rowspan: 4, colspan: 1, sourceRow: 2 }])
  expect(editTransport(saved, 'extra:2', 0, 'split')).toBe('')
  expect(transportLayout(saved).tests[2]?.values).toEqual(['测试前检查', '', '', '', '', '外箱完好', ''])
  expect(saved.transportMerges).toBeUndefined()
})

it('divides a cell into independent columns without adding rows or disturbing adjacent rectangles', () => {
  const form = draft()
  form.transport = { check: { N: '2CTN', R: '第一格' }, size: { R: '包装尺寸' } }
  expect(editTransport(form, 'check', 2, 'right')).toBe('')
  expect(editTransport(form, 'check', 2, 'down')).toBe('')
  expect(editTransport(form, 'check', 5, 'split')).toBe('')
  expect(form.transportRows).toBeUndefined()
  form.transport.check!.splits!.R![0] = '第二格'
  expect(editTransport(form, 'check', 5, 'split', 1)).toBe('')
  expect(editTransport(form, 'check', 5, 'right')).toContain('已填写')
  expect(editTransport(form, 'check', 6, 'left')).toContain('已拆分')
  const saved = applicationSnapshot(form)
  expect(isApplication(saved)).toBe(true)
  const layout = transportLayout(saved)
  const cells = transportMergeCells(layout)
  expect(cells.get('O17')).toMatchObject({ rowspan: 2, colspan: 2 })
  expect(cells.has('N18')).toBe(false)
  expect(cells.has('R18')).toBe(false)
  expect(layout.tests.slice(0, 2).map(t => t.values[5])).toEqual(['第一格', '包装尺寸'])
  expect(layout.tests[0]?.splits[5]).toEqual(['第二格', ''])
  expect(saved.transport).toEqual(form.transport)
  expect(editTransport(form, 'check', 5, 'left', 2)).toBe('')
  expect(form.transport.check!.splits!.R).toEqual(['第二格'])
  form.transport.check!.splits!.R![0] = ''
  expect(editTransport(form, 'check', 5, 'right')).toBe('')
  expect(form.transport.check).toEqual({ N: '2CTN', R: '第一格' })
  expect(saved.transport?.check?.splits?.R).toEqual(['第二格', ''])
  expect(isApplication({ ...saved, transportMerges: [{ rows: ['check'], start: 'R', end: 'S' }] })).toBe(false)
})

it('keeps split values with their row and removes them on deletion or omission of the report', () => {
  const form = draft()
  expect(editTransport(form, 'check', 5, 'split')).toBe('')
  expect(editTransport(form, 'check', 5, 'above')).toBe('')
  expect(transportLayout(form).tests[1]?.splits[5]).toEqual([''])
  expect(applicationSnapshot({ ...form, description: '' }).transport).toBeUndefined()
  expect(editTransport(form, 'check', 5, 'delete')).toBe('')
  expect(form.transport).toBeUndefined()
})

it('does not carry an omitted custom row onto a replacement with the same ID', () => {
  const form = draft()
  form.testPlan = [[{ id: 65, name: '原项目' }], []]
  form.items = [65]
  expect(editTransport(form, 'test:65', 6, 'delete')).toBe('')
  expect(isApplication(applicationSnapshot(form))).toBe(true)
  expect(changeTest(form, 0, '替换', 65, '新项目')).toBe('')
  expect(form.transportOmitted).toBeUndefined()
  expect(transportLayout(form).tests.at(-1)?.name).toContain('新项目')
  expect(isApplication(applicationSnapshot(form))).toBe(true)
})

it('rejects invalid row IDs, unknown anchors, orphaned values and overlapping or discontiguous merges', () => {
  const form = draft()
  const extra = { key: 'extra:1', after: 'check' }
  const merge = { rows: ['check', 'size'], start: 'N', end: 'O' }
  for (const edits of [
    { transportOmitted: null }, { transportOmitted: ['test:65'] }, { transportOmitted: ['check', 'check'] },
    { transportOmitted: ['test:057'] }, { transportOmitted: ['extra:1'] }, { transportOmitted: ['test:57', 'test:57'] },
    { transportRows: null }, { transportRows: [extra, extra] },
    { transportRows: [{ ...extra, key: 'test:31' }] }, { transportRows: [{ ...extra, after: 'extra:1' }] },
    { transport: { 'extra:1': { N: '1CTN' } } },
    { transport: { check: { splits: { R: '错误' } } } },
    { transport: { check: { splits: { R: [] } } } },
    { transport: { check: { splits: { T: [''] } } } },
    { transport: { check: { splits: { P: ['-2'] } } } },
    { transportMerges: [null] }, { transportMerges: [merge, merge] },
    { transportMerges: [{ ...merge, rows: ['check', 'weight'] }] },
    { transportMerges: [{ ...merge, rows: ['test:47'] }] },
    { transportMerges: [{ ...merge, start: 'L' }] },
    { transportMerges: [{ ...merge, source: 'weight' }] },
    { transportMerges: [{ ...merge, source: 'size' }] },
    { transportMerges: [{ ...merge, end: 'M' }] },
  ]) expect(isApplication({ ...form, ...edits })).toBe(false)
})
