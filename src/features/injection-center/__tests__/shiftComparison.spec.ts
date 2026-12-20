import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { activeDay, compareShifts, shiftSummary } from '../shiftComparison'
import { offsetDay } from '../productionTime'
import type { Board, Entry, Line, Shot } from '../model'
import ShiftComparison from '../ShiftComparison.vue'

const day = '2026-12-19'
const line = (id: string, changes: Partial<Line> = {}) =>
  ({
    id,
    bill: 'P-101',
    name: '外壳',
    machine: '新01',
    mold: 'MX-2406',
    color: '红色',
    sku: id,
    status: '已排',
    owner: 'huaxing',
    left: 500,
    ...changes,
  }) as Line
const shot = (id: string, qty: number, changes: Partial<Shot> = {}) =>
  ({
    line: id,
    day,
    shift: '白班',
    factory: 'huaxing',
    qty,
    ...changes,
  }) as Shot
const edit = (id: string, qty: number): Entry => ({ id, qty, shift: '白班', day, note: '试录' })
function board(shots: Shot[], more: Partial<Board> = {}): Board {
  return {
    rows: [line('a'), line('b'), line('c')],
    machines: [{ id: '新01' }, { id: '旧02' }],
    shots,
    factory: 'huaxing',
    shift: { day, shift: '白班' },
    shiftChecks: [],
    ...more,
  } as Board
}
describe('白夜班对照', () => {
  it('本厂七个生产日内同格多笔求净数，更正到 0 可区别于未登记', () => {
    const b = board([
      shot('a', 520),
      shot('a', 40),
      shot('a', -560),
      shot('b', 20, { shift: '夜班' }),
      shot('b', 500, { shift: '期初' }),
      shot('b', 150, { factory: 'huadeng' }),
      shot('c', 900, { day: '2026-12-12' }),
    ])
    const { rows, columns, days } = compareShifts(b, [], day)
    expect(columns).toHaveLength(14)
    expect(days[0]).toBe('2026-12-13')
    expect(rows).toHaveLength(2)
    expect(rows[0]?.cells[12]!.confirmed).toBe(0)
    expect(rows[1]?.cells[12]!.confirmed).toBeUndefined()
    const info = shiftSummary(rows, columns.length)
    expect(info.white).toBe(0)
    expect(info.night).toBe(20)
    expect(info.total).toBe(20)
    expect(info.byDay[5]).toBeUndefined()
    expect(info.byDay[6]).toBe(20)
  })
  it('跨年按夜班起始日归属，已结束夜班后的白班可录，下一夜班不能提前录', () => {
    const b = board([shot('a', 420, { day: '2026-12-31', shift: '夜班' })], {
      shift: { day: '2026-12-31', shift: '夜班' },
    })
    expect(activeDay(b.shift)).toBe('2027-01-01')
    const m = compareShifts(b, [], '2027-01-02')
    expect(m.columns[12]).toMatchObject({ current: true, day: '2027-01-01', shift: '白班' })
    expect(m.columns[13]?.future).toBe(true)
    expect(m.rows[0]?.cells[11]?.confirmed).toBe(420)
    expect(offsetDay('2028-03-01', -1)).toBe('2028-02-29')
  })
  it('跨班只更新可登记时段，保留草稿和待核原班次', async () => {
    const b = board([shot('a', 160)], {
      shift: { day: '2026-12-18', shift: '夜班' },
      shiftChecks: [{ id: 'b', source: '交接', machines: ['旧02'] }],
    })
    const view = mount(ShiftComparison, {
      props: { board: b, day, query: '', entries: [edit('a', 30)], disabled: false },
    })
    const night = () => view.get('[data-series="a"] [data-cell="13"]')
    expect(night().attributes('disabled')).toBeDefined()
    await view.setProps({ latestClosed: { day, shift: '白班' } })
    expect(night().attributes('disabled')).toBeUndefined()
    await view.setProps({ latestClosed: { day, shift: '夜班' } })
    expect(view.get('input[type="date"]').attributes('max')).toBe('2026-12-20')
    expect(view.get('[data-series="a"] [data-cell="12"]').text()).toContain('待 190')
    expect(view.get('[data-series="b"] [data-cell="11"]').text()).toBe('待核')
    expect(view.get('[data-series="b"] [data-cell="13"]').text()).not.toBe('待核')
    expect(view.get('.ic-compare-kpi').text()).toContain('合计 160 啤')
    view.unmount()
  })
  it('更正草稿和明确录零不重复计入实绩，不推断其他日期漏报', () => {
    const b = board([shot('a', 120)], {
      shiftChecks: [
        { id: 'b', source: '交接', machines: ['旧02'] },
        { id: 'c', source: '发布', machines: ['新01'] },
      ],
    })
    const m = compareShifts(b, [edit('a', -120), edit('b', 0)], day)
    expect(m.rows[0]?.cells[12]).toEqual({ confirmed: 120, draft: 0 })
    expect(m.rows[1]?.cells[12]).toEqual({ draft: 0 })
    expect(m.rows[2]?.cells[12]?.missing).toContain('发布')
    expect(m.rows[2]?.cells[10]?.missing).toBeUndefined()
    expect(shiftSummary(m.rows, 14)).toMatchObject({
      total: 120,
      white: 120,
      night: undefined,
      drafts: 2,
      checks: 1,
    })
  })
  it('同单同模明细不合并，已归档和外发的本厂历史实报仅查看', () => {
    const b = board([shot('a', 240), shot('b', 150), shot('c', 50)], {
      rows: [
        line('c', { machine: '旧02', status: '外发' }),
        line('a', { status: '已归档' }),
        line('b', { left: 0 }),
      ],
    })
    const m = compareShifts(b, [], day)
    expect(m.rows.map((r) => [r.line.id, r.total, r.editable])).toEqual([
      ['a', 240, false],
      ['b', 150, true],
      ['c', 50, false],
    ])
    expect(
      shiftSummary(
        m.rows.filter((r) => r.line.id === 'c'),
        14,
      ).total,
    ).toBe(50)
    expect(shiftSummary(m.rows, 14)).toMatchObject({ max: 240, total: 440 })
  })
  it('允许相同任务中已确认数和多笔暂存增减同时呈现', () => {
    const b = board([shot('a', 460), shot('a', 55)])
    const m = compareShifts(b, [edit('a', 10), edit('a', -20)], day)
    expect(m.rows[0]?.cells[12]).toEqual({ confirmed: 515, draft: 505 })
    expect(shiftSummary(m.rows, 14).total).toBe(515)
  })
  it('没有记录的日期不生成零产量或任务', () => {
    const m = compareShifts(board([]), [], day)
    expect(m.rows).toEqual([])
    expect(shiftSummary(m.rows, 14)).toMatchObject({
      white: undefined,
      night: undefined,
      total: undefined,
    })
  })
  it('点格子只传目标明细、日期、班次和返回位置，保留货号区分', async () => {
    const b = board([shot('a', 160), shot('b', 240, { shift: '夜班' })])
    const view = mount(ShiftComparison, {
      props: { board: b, day, query: '', entries: [], disabled: false },
    })
    expect(view.text()).toContain('货号 a')
    expect(view.text()).toContain('货号 b')
    await view.get('[data-series="b"] button[data-cell="13"]').trigger('click')
    expect(view.emitted('locate')).toEqual([
      [{ id: 'b', day, shift: '夜班', through: day, query: '' }],
    ])
    await view.setProps({ disabled: true })
    expect(
      view.get('[data-series="b"] button[data-cell="12"]').attributes('disabled'),
    ).toBeDefined()
    view.unmount()
  })
})
