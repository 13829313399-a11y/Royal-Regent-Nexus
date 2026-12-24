import { describe, expect, it } from 'vitest'
import {
  axisDay,
  shiftWindow,
  timeLane,
  segments,
  slotTimes,
  inWindow,
  visibleGap,
  firstRunDay,
} from '../timeline'
import { dayMs, hour, wallTime } from '../productionTime'
import type { Line, Slot } from '../model'

function task(id: string, updates: Partial<Slot> = {}): Line {
  return {
    id,
    left: 80,
    machine: '新01',
    status: '已排',
    slot: {
      prepare: '2026-12-17T08:00',
      start: '2026-12-17T10:00',
      end: '2026-12-17T20:00',
      setup: 120,
      blocked: false,
      ...updates,
    },
  } as Line
}
const win = shiftWindow('2026-12-17', 1, [])
describe('按生产日投影机台占用', () => {
  it('凌晨沿用前一生产日，08:00 的交界不重复', () => {
    expect(axisDay('2027-01-01T07:59:59')).toBe('2026-12-31')
    expect(axisDay('2027-01-01T08:00')).toBe('2027-01-01')
    expect(inWindow(wallTime('2026-12-17T08:00'), win)).toBe(true)
    expect(inWindow(wallTime('2026-12-18T08:00:00'), win)).toBe(false)
    expect(shiftWindow('2028-02-28', 3, []).days.map((d) => d.date)).toEqual([
      '2028-02-28',
      '2028-02-29',
      '2028-03-01',
    ])
  })
  it('保留服务端分钟精度，不按任务均分，工具空档空出', () => {
    const r = task('a', { prepare: '2026-12-17T09:00', start: '2026-12-17T11:02:24', setup: 122.4 })
    const t = timeLane([r], [r], win).tracks[0]!
    expect(t.setup[0]!.left).toBeCloseTo(100 / 24)
    expect(t.setup[0]!.width).toBeCloseTo((122.4 * 100) / 1440)
    expect(t.run[0]!.left).toBeCloseTo((182.4 * 100) / 1440)
    expect(t.run[0]!.left + t.run[0]!.width).toBeCloseTo(50)
  })
  it('相邻生产日连成一条，跨休息日跳开，保留截断方向', () => {
    const w = shiftWindow('2026-12-17', 4, ['2026-12-19'])
    const parts = segments(w.start - hour, w.end + hour, w)
    expect(parts).toEqual([
      { left: 0, width: 50, carry: true, continues: true },
      { left: 75, width: 25, carry: true, continues: true },
    ])
    expect(segments(w.start + dayMs * 2, w.start + dayMs * 3, w)).toEqual([])
    expect(segments(w.start, w.end, shiftWindow('2026-12-17', 4, []))).toEqual([
      { left: 0, width: 100, carry: false, continues: false },
    ])
  })
  it('横向只展示部分日期时按实际可见时段提供最近的前后定位', () => {
    const slots = [
      { left: 70, width: 8 },
      { left: 10, width: 10 },
      { left: 0, width: 5 },
      { left: 96, width: 4 },
    ]
    expect(visibleGap(slots, { left: 20, right: 70 })).toEqual({ before: 20, after: 70 })
    expect(visibleGap(slots, { left: 18, right: 25 })).toBeUndefined()
    expect(visibleGap(slots, { left: 40, right: 74 })).toBeUndefined()
    expect(visibleGap(slots.slice(1, 3), { left: 80, right: 100 })?.before).toBe(20)
  })
  it('休息日不误判为已定位，跨天搜索可跳到实际开啤的生产日', () => {
    const off = ['2026-12-18', '2026-12-19']
    const r = task('a', { end: '2026-12-20T10:00' })
    const lane = timeLane([r], [r], shiftWindow('2026-12-18', 1, off))
    expect(lane.tracks).toHaveLength(0)
    expect(lane.previous).toBe('2026-12-17')
    expect(lane.next).toBe('2026-12-20')
    expect(firstRunDay([r], off)).toBe('2026-12-17')
    const night = task('night', { start: '2026-12-18T08:00', end: '2026-12-21T01:00' })
    expect(firstRunDay([night], off)).toBe('2026-12-20')
    expect(firstRunDay([night], [...off, '2026-12-20'])).toBeUndefined()
    expect(firstRunDay([task('blocked', { blocked: true })], off)).toBeUndefined()
  })
  it('转模跨休息日也不占用休息时段', () => {
    const w = shiftWindow('2026-12-17', 3, ['2026-12-18'])
    const r = task('a', {
      prepare: '2026-12-18T07:00',
      start: '2026-12-19T09:00',
      end: '2026-12-19T11:00',
    })
    const t = timeLane([r], [r], w).tracks[0]!
    expect(t.setup).toHaveLength(2)
    expect(t.setup[0]!.width + t.setup[1]!.width).toBeCloseTo(100 / 36)
    expect(t.run[0]!.width).toBeCloseTo(100 / 36)
  })
  it('实际队列决定整机占用，筛选不把前单画成空闲，不增加选择范围', () => {
    const first = task('first'),
      next = task('next', {
        prepare: '2026-12-17T20:00',
        start: '2026-12-17T22:00',
        end: '2026-12-18T09:00',
      })
    const chosen = [next]
    const lane = timeLane([first, next], chosen, win)
    expect(lane.tracks.map((t) => [t.row.id, t.contextual])).toEqual([
      ['first', true],
      ['next', false],
    ])
    expect(lane.tracks[1]!.run[0]!.continues).toBe(true)
    expect(chosen).toEqual([next])
  })
  it('时间未定和暂离机台的任务只保留在明细，绝不凭欠数画生产条', () => {
    const r = task('a', { blocked: true })
    const bad = task('b', { start: '2026-12-18T21:45' })
    const detached = { ...task('c'), detached: '2026-12-17T09:00' }
    const hold = { ...task('d'), slot: undefined, status: '暂停' }
    const list = [r, bad, detached, hold]
    const lane = timeLane(list, list, win)
    expect(lane.tracks).toEqual([])
    expect(lane.unscheduled).toEqual(list)
    for (const x of [{ left: 0 }, { machine: '' }, { status: '已归档' }])
      expect(slotTimes({ ...task('e'), ...x })).toBeUndefined()
  })
  it('跨月超出首屏的任务可以直达，边界结束不重复作图', () => {
    const after = task('later', {
      prepare: '2027-04-03T06:00',
      start: '2027-04-03T09:00',
      end: '2027-04-10T08:00',
    })
    const before = task('prior', {
      prepare: '2026-12-16T00:00',
      start: '2026-12-16T02:00',
      end: '2026-12-17T08:00',
    })
    const lane = timeLane([before, after], [before, after], win)
    expect(lane.tracks).toHaveLength(0)
    expect(lane.next).toBe('2027-04-02')
    expect(lane.previous).toBe('2026-12-16')
  })
})
