import type { EpCell, EpControl, Sheet } from '../ep/report'
import { extraRows, testRows, type TestPlan } from './application'

// The standalone request and report covers use the same expandable grid.
export function buildApplicationSheet(base: Sheet, plan?: TestPlan): Sheet {
  const extra = 9 + extraRows(plan)
  const tests = testRows(plan).flat()
  const rowHeight = base.heights[18]!
  const heights = [...base.heights.slice(0, 34), ...Array(extra).fill(rowHeight), ...base.heights.slice(34, 42)]
  const move = (cell: EpCell, y: number) => ({
    ...cell, ref: cell.ref[0] + String(y), y,
    label: cell.label?.replace(/ \d+$/, ' ' + y),
  })
  const cells = base.cells.filter(c => c.y < 19)
  const blank = base.cells.filter(c => c.y === 19)
  for (let y = 19; y < 36 + extra; y++) {
    for (const cell of blank) cells.push(move(cell, y))
  }
  for (const cell of base.cells.filter(c => c.y >= 36 && c.y <= 42)) {
    cells.push(move(cell, cell.y + extra))
  }

  const footer = base.controls.filter(c => c.id >= 13 && c.id <= 15).map(c => {
    const box = [...c.box]
    box[1] = box[1]! + rowHeight * extra
    return { ...c, box }
  })
  const top = heights.slice(0, 18).reduce((a, b) => a + b, 0)
  const checks = tests.map(({ id, caption, row, side, other }): EpControl => ({
    id, label: caption,
    box: [side ? 452 : 3, top + (row - 19) * rowHeight + 2, other ? 118 : side ? 282 : 269, 24],
    part: 'xl/jdecontrols/jdecontrol' + id + '.xml', media: 'xl/media/image' + id + '.png',
  }))
  const controls = [...base.controls.filter(c => c.id <= 10), ...checks, ...footer]
  return { ...base, heights, cells, controls }
}
