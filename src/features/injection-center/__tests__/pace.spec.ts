import { describe, it, expect } from 'vitest'
import {
  currentPace,
  gapText,
  paceDate,
  paceLabels,
  paceRows,
  percent,
  planMark,
  planTitle,
  progress,
  shiftChart,
  unknownReason,
} from '../pace'
import type { Board, Line, PaceReport } from '../model'

const sample = { actual: 6400, planned: 9600 }
const estimate = {
  late: 1,
  standardLate: 0,
  warning: true,
  afterRun: true,
  end: '2027-01-06T08:00',
  stock: '2027-01-09T08:00',
  standardEnd: '2027-01-05T08:00',
  standardStock: '2027-01-08T08:00',
}
const report: PaceReport = {
  through: '2027-01-01T08:00:00',
  release: 42,
  lines: {
    a: { ...sample, estimate: { ...estimate, afterRun: false } },
    b: { estimate },
    c: { actual: 0, planned: 950, reason: '上一班未生产，暂不推算' },
  },
}
const shift = { day: '2026-12-31', shift: '夜班' }
const board = { shift, pace: report } as Board
const one = (id: string, values: Partial<Line> = {}) =>
  ({
    id,
    done: 6400,
    left: 9600,
    qty: 16000,
    bill: 'P-01',
    sku: 'RR-8404',
    mold: 'MX-2406',
    machine: '旧07',
    rank: 1,
    status: '生产中',
    name: '外壳',
    ...values,
  }) as Line

describe('交班进度与班产推算', () => {
  it('同机同名同单按颜色、货号消歧，单独检索后仍能回认明细', () => {
    const red = one('a', { color: '红色', sku: 'XA' }),
      blue = one('b', { color: '蓝色', sku: 'XB' })
    const red2 = one('c', { color: '红色', sku: 'XC' }),
      other = one('d', { machine: '新01' })
    const labels = paceLabels([red, blue, red2, other])
    expect(labels.get('a')).toContain('红色')
    expect(labels.get('a')).toContain('货号 XA')
    expect(labels.get('b')).toContain('蓝色')
    expect(labels.get('c')).toContain('货号 XC')
    expect(labels.has('d')).toBe(false)
    expect(new Set(paceLabels([one('L1000001'), one('L2000001')]).values()).size).toBe(2)
    expect(paceLabels([other, red2, red, blue])).toEqual(labels)
    expect(paceRows([red, blue, red2], report, '货号 XC', labels).map(({ r }) => r.id)).toEqual([
      'c',
    ])
    expect(paceLabels([red, { ...red, id: 'e', tool: '备用模' }]).get('e')).toContain('备用模')
  })
  it('同一行的实报柱高与标准班产共用零点和比例', () => {
    const values = {
      median: 1050,
      samples: [1000, 1050, 1250].map((qty, i) => ({ qty, shift: '白班', day: '2026-12-1' + i })),
    }
    const slow = shiftChart(3200, values)!
    expect(slow.mark).toBe('100%')
    expect(slow.bars[0]?.height).toBe('62.5%')
    expect(shiftChart(2000, values)?.mark).toBe('80%')
    expect(shiftChart(3200, sample)).toBeUndefined()
  })
  it('跨年推算保留年份，不会把明年的完工看作今年', () => {
    expect(paceDate('2027-01-03T08:30:00', '2026-12-19', true)).toBe('2027-01-03 08:30')
    expect(paceDate('2027-01-06', '2026-12-19')).toBe('2027-01-06')
    expect(paceDate('2026-12-26', '2026-12-19')).toBe('12-26')
  })
  it('按北京时间归属跨年夜班，班次或数据过期时撤下刻度和预警', () => {
    expect(currentPace(board, shift, false)).toBe(report)
    expect(currentPace(board, shift, true)).toBeUndefined()
    expect(currentPace(board, { ...shift, shift: '白班' }, false)).toBeUndefined()
    expect(currentPace(board, { ...shift, day: '2027-01-01' }, false)).toBeUndefined()
    expect(
      currentPace({ ...board, pace: { ...report, through: '2027-01-01T20:00' } }, shift, false),
    ).toBeUndefined()
    expect(currentPace({ ...board, pace: undefined }, shift, false)).toBeUndefined()
    const day = { day: '2026-12-30', shift: '白班' }
    const expected = { ...report, through: '2026-12-30T20:00' }
    expect(currentPace({ ...board, shift: day, pace: expected }, day, false)).toBe(expected)
  })
  it('实际数和计划数同时保留，不能把本班新增量混进上一班的计划差', () => {
    expect(planMark(one('a'), report)).toBe(9600)
    expect(planTitle(one('a'), report)).toContain(
      '实际 6,400 啤（40%） · 计划 9,600 啤（60%） · 落后 3,200 啤',
    )
    expect(planTitle(one('a', { done: 6410 }), report)).toBe('')
    expect(planMark(one('a'))).toBeUndefined()
    expect(planMark(one('b'), report)).toBeUndefined()
    expect(planMark(one('c', { done: 0 }), report)).toBe(950)
    expect(gapText({ actual: 0, planned: 0 })).toBe('符合计划')
    expect(gapText({ actual: 1, planned: 0 })).toBe('领先 1 啤')
    expect(gapText({ actual: 1 })).toBe('')
  })
  it('区分满额与接近满额，极小实报不能显示成零', () => {
    expect(progress(14, 12)).toBe(100)
    expect(progress(1, 0)).toBe(0)
    expect(percent(0, 16000)).toBe('0%')
    expect(percent(1, 16000)).toBe('<0.1%')
    expect(percent(15999, 16000)).toBe('>99.9%')
    expect(percent(16000, 16000)).toBe('100%')
  })
  it('优先显示真正受影响的在制和后单，不改变原顺序或替其他订单推断', () => {
    const source = [
      one('z', { machine: '机02' }),
      one('b', { rank: 2, name: '电池盖', status: '已排' }),
      one('a'),
      one('f', { left: 0 }),
      one('c', { machine: '新02', status: '已排' }),
      one('d', { status: '已排' }),
    ]
    const keys = (s: string) => paceRows(source, report, s).map((x) => x.r.id)
    expect(keys('旧07')).toEqual(['a', 'b'])
    expect(keys('电池盖')).toEqual(['b'])
    expect(keys('rr-8404').slice(0, 2)).toEqual(['a', 'b'])
    expect(keys('')).toEqual(['a', 'b', 'z', 'c'])
    expect(source[0]!.id).toBe('z')
    expect(paceRows(source, undefined, '').every((x) => !x.p && x.r.status === '生产中')).toBe(true)
  })
  it('缺席、尚无发布、零产量的说明不同', () => {
    expect(unknownReason(undefined, undefined)).toMatch(/刷新/)
    expect(unknownReason(undefined, { ...report, release: 0 })).toContain('没有已发布')
    expect(unknownReason(report.lines.c, report)).toContain('未生产')
  })
})
