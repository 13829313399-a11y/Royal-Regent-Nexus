import { expect, it } from 'vitest'
import { type Board, type Entry, type Line, type Shot } from '../model'
import {
  largeChange,
  productionHistory,
  outputChecks,
  releaseChecks,
  standardCheck,
} from '../productionChecks'
import { recordTotals } from '../workflow'

const factory = 'huaxing'
const base = {
  owner: factory,
  id: 'a',
  mold: 'M',
  tool: 'M1',
  target: 4800,
  material: 'PP',
  qty: 16000,
  left: 12000,
  done: 4000,
  machine: '新01',
  status: '生产中',
} as Line
const other = { ...base, id: 'b', material: 'ABS' }
const day = (n: number) => '2026-12-' + String(n).padStart(2, '0')
function shot(n: number, qty: number, opt: Partial<Shot> = {}): Shot {
  return {
    day: day(n),
    shift: '白班',
    qty,
    factory,
    line: 'a',
    id: 's',
    stamp: day(n) + 'T19:59',
    actor: '试验',
    note: '',
    ...opt,
  }
}
function entry(qty: number, opt: Partial<Entry> = {}): Entry {
  return { day: day(19), shift: '白班', qty, mode: 'total', id: 'a', note: '', ...opt }
}
function board(shots: Shot[], rows = [base, other]) {
  return { factory, rows, shots, at: '2026-08-01', shift: { day: day(19), shift: '白班' } } as Board
}
const past = [11, 12, 13, 14, 15, 16].flatMap((n) => [
  shot(n, 1210),
  shot(n, -310),
  shot(n, 100, { line: 'b' }),
  shot(n, 1000, { shift: '夜班' }),
])
it('只比正数，工模和仓库数量取原值双向对照，数据相同或正常调整保持安静', () => {
  for (const value of [0, NaN, null, undefined, '无', '', -1, Infinity, 4799, 4900, 4800])
    expect(largeChange(4800, value)).toBe(false)
  expect(standardCheck('M', 4800, '48000')?.reason).toMatch(/4,800.*48,000/)
  expect(standardCheck(' m ', '4,800', ' 48,000 ')?.reason).toMatch(/4,800.*48,000/)
  expect(standardCheck('m', '4800', '48,00')).toBeUndefined()
  expect(standardCheck('M', 100, '1,5')).toBeUndefined()
  expect(largeChange(4800, 600)).toBe(true)
  expect(largeChange(600, 4800)).toBe(true)
  expect(largeChange(601, 4800)).toBe(false)
  expect(standardCheck('M', 4800, 4800)).toBeUndefined()
})
it('同一副模在不同原料订单上的实际流水合并到班，更正取净额，累计、零产量和期初不进入样本', () => {
  const extra = [
    shot(17, 0),
    shot(17, 700, { shift: '期初' }),
    shot(16, 8000, { factory: 'huadeng' }),
    shot(15, 7000, { line: 'c' }),
    shot(13, 6000, { line: 'd' }),
    shot(14, 777, { line: 'unknown' }),
    shot(17, 8000, { line: 'loan' }),
    shot(13, 4200, { line: 'away' }),
    shot(18, 8800, { line: 'foreign' }),
  ]
  const b = board(
    [...past, ...extra],
    [
      base,
      other,
      { ...base, id: 'c', mold: 'N' },
      { ...base, id: 'd', tool: 'M2' },
      { ...base, id: 'loan', loan: '跨厂' },
      { ...base, id: 'away', shipment: '已发' },
      { ...base, id: 'foreign', owner: 'huadeng' },
    ],
  )
  const history = productionHistory(b)
  const out = outputChecks(history, [entry(6200)])
  expect(out).toHaveLength(1)
  expect(out[0]?.reason).toMatch(/12 班.*1,000/)
  expect(history.daily('M')).toBeUndefined()
  expect(
    outputChecks(history, [
      entry(52000, { id: 'foreign' }),
      entry(52000, { id: 'loan' }),
      entry(52000, { id: 'away' }),
    ]),
  ).toHaveLength(0)
  expect(standardCheck('M', undefined, 48000, productionHistory(board(past)))?.reason).toMatch(
    /6.*2,000/,
  )
})
it('历史必须足够且集中，补录不参考本班、以后班次、未结束或过期记录', () => {
  const check = (shots: Shot[], e = entry(8000)) =>
    outputChecks(productionHistory(board(shots)), [e])
  expect(check([11, 12, 13, 14].map((n) => shot(n, 1000)))).toEqual([])
  expect(check([11, 12, 13, 14, 15].map((n) => shot(n, 1000)))).toHaveLength(1)
  expect(check([1000, 2000, 300, 100, 800].map((n, i) => shot(i + 1, n)))).toEqual([])
  expect(check(past, entry(8000, { day: day(13) }))).toEqual([])
  expect(check([11, 12, 13, 14, 19].map((n) => shot(n, 1000)))).toEqual([])
  expect(
    check(
      [11, 12, 13, 14, 20].map((n) => shot(n, 1000)),
      entry(8000, { day: day(21) }),
    ),
  ).toEqual([])
  expect(check(past.map((s) => ({ ...s, day: s.day.replace('-12-', '-10-') })))).toEqual([])
})
it('单笔及批量按最终班产核对，追加、覆盖、改小、零和正常超啤不制造多重提醒', () => {
  const b = board([...past, shot(19, 700)])
  const history = productionHistory(b)
  const large = recordTotals([], [entry(8000)], b)
  expect(large[0]).toMatchObject({ qty: 7300, actual: 8000 })
  expect(outputChecks(history, large)[0]?.total).toBe(8000)
  expect(
    outputChecks(history, [entry(5500, { mode: 'add' }), entry(1300, { mode: 'add' })])[0]?.total,
  ).toBe(7500)
  expect(outputChecks(history, [entry(7100, { mode: 'add' }), entry(1200)])).toEqual([])
  expect(outputChecks(history, recordTotals(large, [entry(0)], b))).toEqual([])
  expect(outputChecks(history, [entry(-100, { mode: 'add' })])).toEqual([])
  expect(outputChecks(history, [entry(4800)])).toEqual([])
  expect(outputChecks(productionHistory(board([shot(19, 12500)])), [entry(12200)])).toEqual([])
  const full = productionHistory(board([], [{ ...base, done: 14800, left: 1200 }]))
  expect(outputChecks(full, [entry(1400)])).toEqual([])
  expect(outputChecks(full, [entry(48000)])[0]?.reason).toMatch(/标准日产量.*4,800/)
})
it('稳定班产有独立证据时才提醒，不因高速机略快而把正常班次视为错报', () => {
  const h = productionHistory(board([11, 12, 13, 14, 15, 16].map((n) => shot(n, 2400))))
  expect(outputChecks(h, [entry(9599)])).toEqual([])
  expect(outputChecks(h, [entry(9600)])).toHaveLength(1)
})
it('发布提示只看所选明细，每模最多一次，必须有本厂白夜两班都有产量的生产日', () => {
  const wrong = { ...base, target: 48000 }
  const h = productionHistory(
    board([...past, shot(19, 1000), shot(19, 1000, { shift: '夜班' })], [wrong, other]),
  )
  expect(h.daily('M')).toEqual({ count: 6, value: 2000 })
  expect(releaseChecks(h, [{ ...wrong, id: 'absent' }])).toEqual([])
  expect(releaseChecks(h, [{ ...wrong, left: 0 }])).toEqual([])
  expect(releaseChecks(h, [other])).toEqual([])
  expect(releaseChecks(h, [wrong, { ...other, target: 48000 }])).toHaveLength(1)
  expect(
    releaseChecks(productionHistory(board(past.filter((s) => s.shift === '白班'))), [wrong]),
  ).toEqual([])
  expect(
    releaseChecks(productionHistory(board(past.filter((s) => s.day < day(15)))), [wrong]),
  ).toEqual([])
})
