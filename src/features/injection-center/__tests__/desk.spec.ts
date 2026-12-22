import { describe, it, expect, vi } from 'vitest'
import { computed } from 'vue'
import { mount } from '@vue/test-utils'
import { type Board, type Line, type Shot, type Slot, type PaceSuggestion } from '../model'
import {
  lastOutputs,
  quickBatch,
  sameTask,
  margin,
  shiftDelta,
  shiftScale,
  trialStations,
} from '../desk'
import { reviewGroups } from '../releaseReview'
import { productionImpact, releaseDiff, submission } from '../workflow'
import { paceKey } from '../pace'
import ReleaseReview from '../ReleaseReview.vue'
import DeadlineGuide from '../DeadlineGuide.vue'
import QuickShift from '../QuickShift.vue'

vi.mock('@/lib/http', () => ({ http: {} }))
const slot: Slot = {
  level: '可接',
  reasons: [],
  issues: [],
  blocked: false,
  change: '转模转色',
  setup: 120,
  prepare: '2026-12-21T20:00:00',
  start: '2026-12-21T22:00:00',
  end: '2026-12-22T03:00:00',
  stock: '2026-12-25T03:00:00',
  late: 0,
}
function task(id: string, machine = '旧07', rank = 1): Line {
  return {
    id,
    name: id,
    machine,
    rank,
    bill: 'P1',
    sku: 'Q1',
    mold: 'M' + id,
    tool: 'M' + id,
    qty: 1200,
    done: 0,
    left: 1200,
    target: 2400,
    owner: 'huaxing',
    material: 'PP',
    status: '已排',
    slot: { ...slot },
    due: '2026-12-25',
    source: '示例',
  }
}
function board(rows: Line[]): Board {
  return {
    factory: 'huaxing',
    actor: '排期员',
    version: 2,
    at: slot.start!,
    anchor: '',
    daysOff: [],
    releases: 1,
    source: '示例',
    shift: { day: '2026-12-19', shift: '白班' },
    shots: [],
    rates: {},
    machines: [{ id: '旧07' }, { id: '新34' }, { id: '新01' }],
    published: rows.map((r) => ({ ...r, ...r.slot })),
    rows,
    tools: {},
    labels: { material: '原料' },
    shipments: [],
    issues: [],
  }
}
function shot(qty: number, patch: Partial<Shot> = {}): Shot {
  return {
    factory: 'huaxing',
    line: 'A',
    day: '2026-12-19',
    shift: '白班',
    id: String(qty),
    qty,
    note: '',
    stamp: '',
    actor: '排期员',
    ...patch,
  }
}
describe('排期台的上班实报', () => {
  it('同单同色不同明细、跨厂或跨班均不串数，更正净额为零依然是已报', () => {
    const b = board([task('A'), task('B')])
    b.shots = [
      shot(100),
      shot(-100),
      shot(81, { day: '2026-12-18' }),
      shot(91, { factory: 'huadeng' }),
      shot(9, { shift: '夜班' }),
    ]
    const map = lastOutputs(b)
    expect(map.has('B')).toBe(false)
    const cell = map.get('A')!
    expect(cell.actual).toBe(0)
    expect(quickBatch(b, cell, '0')).toEqual([])
    b.shots.push(shot(55))
    const input = quickBatch(b, lastOutputs(b).get('A')!, '42')
    expect(input[0]?.qty).toBe(-13)
    expect(submission(input)).toEqual([{ id: 'A', ...b.shift, qty: 42, mode: 'total', note: '' }])
  })
  it('只给唯一机台的待核明细提供快捷补录，空、负、小数和超限均不能提交', () => {
    const b = board([task('A'), task('B'), task('C'), { ...task('D'), inventoryReview: true }])
    b.shiftChecks = [
      ['A', ['旧07']],
      ['B', ['新34']],
      ['C', ['旧07', '新34']],
      ['D', ['旧07']],
    ].map((v) => ({
      id: v[0] as string,
      machines: v[1] as string[],
      source: '交接',
    }))
    const cells = lastOutputs(b),
      cell = cells.get('A')!
    expect([...cells.keys()]).toEqual(['A'])
    expect(cell.pending).toBe(true)
    for (const bad of ['', ' ', '1e5', '-1', '5.1', '1000000001'])
      expect(quickBatch(b, cell, bad)).toEqual([])
    expect(submission(quickBatch(b, cell, '0'))[0]?.qty).toBe(0)
    expect(sameTask(cell.row, task('A', '新34'))).toBe(false)
    expect(sameTask(cell.row, { ...cell.row, material: 'PC' })).toBe(false)
    expect(sameTask(cell.row, { ...cell.row, done: 55, left: 1145 })).toBe(true)
  })
})
it('实报试算沿用主表交期条件，机型待核不把试算迟期当作确定结论', async () => {
  const row = task('A')
  const b = board([row])
  const result = {
    done: 100,
    left: 1100,
    status: '生产中',
    slot: { ...slot, level: '待核', reasons: ['机型能力待确认'], late: 10 },
  }
  const view = mount(QuickShift, {
    props: {
      cell: { row, actual: 50, pending: false },
      shift: b.shift,
      changed: false,
      invalidated: false,
      busy: false,
      stale: false,
      ready: true,
      loading: false,
      result,
      modelValue: '100',
      message: '',
      checks: [],
      impact: productionImpact(new Map([[row.id, row]]), { A: result }, { A: 50 }),
    },
  })
  expect(view.text()).toContain('交期待核')
  expect(view.text()).not.toContain('晚 10 天')
  await view.setProps({ result: { ...result, slot: { ...slot, late: 10 } } })
  expect(view.text()).toContain('晚 10 天')
  expect(view.text()).not.toContain('交期待核')
})

describe('生产日、班次与交期', () => {
  it('北京时间 08:00 / 20:00 为分界，次日凌晨仍属上一个夜班', () => {
    const before = '2026-12-22T13:07',
      after = '2026-12-22T02:50'
    const d = shiftDelta(before, after)!
    expect([d.from.label, d.to.label, d.early, d.label]).toEqual([
      '12-22 白班',
      '12-21 夜班',
      true,
      '提前 10 小时 17 分钟',
    ])
    expect(shiftDelta('2026-12-31T20:00', '2027-01-01T07:59:59')?.changed).toBe(false)
    expect(shiftDelta('2026-12-31T19:59:59', '2026-12-31T20:00')?.changed).toBe(true)
    const scale = shiftScale([before, after])!
    expect(scale.bands.map((b) => b.label)).toEqual(['12-21 夜', '12-22 白'])
    expect(scale.position(after)).toBeLessThan(scale.position(before))
    expect(shiftScale([before, '2027-01-01T08:00'])).toBeUndefined()
    expect(shiftDelta(undefined, before)).toBeUndefined()
  })
  it('交期当天算按期，次日零时已过截止；不足一分钟不显示为零', () => {
    expect(margin('2026-12-26', '2026-12-26T23:55')?.label).toBe('仅余 5 分钟')
    expect(margin('2026-12-26', '2026-12-26T23:59:59')?.label).toContain('不足 1 分钟')
    expect(margin('2026-12-26', '2026-12-27T00:00')?.tone).toBe('risk')
    expect(margin(undefined, '2026-12-27T00:00')).toBeUndefined()
  })
})
const suggestion: PaceSuggestion = {
  machine: '新34',
  after: 'C',
  before: '',
  change: '转模',
  saved: 36,
  setup: 86.4,
  start: slot.start!,
  end: slot.end!,
  stock: '2026-12-25',
}
function sample() {
  const b = board([task('A'), task('B', '旧07', 9), task('C', '新34')])
  b.pace = {
    through: '2026-12-19T20:00',
    release: 1,
    lines: { B: { suggestion: { ...suggestion } } },
  }
  const rate = {
    id: 'A',
    count: 2,
    limit: 'B',
    required: 1269,
    median: 1050,
    best: 1150,
  }
  b.deadlines = {
    at: '2026-12-19T20:15',
    lines: { A: {}, B: {} },
    runs: { 旧07: rate },
    trials: {
      B: {
        run: { ...rate, count: 1, limit: 'A', required: 1156 },
        head: {},
        prepare: slot.prepare!,
        latest: '2026-12-22T12:00',
        stock: slot.stock!,
      },
    },
  }
  return b
}
describe('关联两台机的试排', () => {
  it('使用真实相邻位置，不改草稿；前后邻单失效时不擅自推断新位置', () => {
    const b = sample(),
      saved = JSON.stringify(b)
    const q = trialStations(b, b.rows[1]!)!
    expect(q.related.map((g) => g.after.map((r) => r.id))).toEqual([['A'], ['C', 'B']])
    expect(q.all).toHaveLength(3)
    expect(JSON.stringify(b)).toBe(saved)
    b.pace!.lines.B!.suggestion!.after = 'missing'
    expect(trialStations(b, b.rows[1]!)).toBeUndefined()
  })
  it('原排期与试放分别显示各自的下限和缺口，失效后撤掉反算', async () => {
    const b = sample()
    const wrapper = mount(DeadlineGuide, {
      props: {
        board: b,
        index: new Map(b.rows.map((r) => [r.id, r])),
        row: b.rows[1]!,
        compare: true,
        expanded: true,
      },
      slots: { default: '<div data-adopt>采纳到草稿</div>' },
      global: { provide: { [paceKey as symbol]: computed(() => b.pace) } },
    })
    expect(wrapper.get('.ic-run-min b').text()).toBe('1,156')
    expect(wrapper.text()).toContain('还差 6 啤')
    expect(wrapper.find('[data-adopt]').exists()).toBe(true)
    await wrapper.findAll('button')[0]!.trigger('click')
    expect(wrapper.get('.ic-run-min b').text()).toBe('1,269')
    expect(wrapper.text()).toContain('还差 119 啤')
    expect(wrapper.find('[data-adopt]').exists()).toBe(false)
    await wrapper.setProps({ board: { ...b, deadlines: undefined } })
    expect(wrapper.find('.ic-deadline').exists()).toBe(false)
  })
})
describe('发布核对按实际影响分组', () => {
  it('准备时点相同但完工推迟时，指明变化的是完工', () => {
    const r = task('A')
    const b = board([r])
    b.labels.end = '预计完工'
    r.slot!.end = '2026-12-22T04:00:00'
    expect(reviewGroups(b, releaseDiff(b, [])).local[0]?.timing).toBe('预计完工推迟 1 小时')
  })
  it('准备和开工未跨班时，明示跨班的完工时点或仅变动的开工时点', () => {
    const first = task('A'),
      second = task('B', '新34')
    const b = board([first, second])
    b.labels.end = '预计完工'
    b.labels.start = '预计开工'
    first.slot!.prepare = '2026-12-21T20:05:00'
    first.slot!.end = '2026-12-22T08:30:00'
    second.slot!.start = '2026-12-21T22:15:00'
    const release = releaseDiff(b, [])
    const view = mount(ReleaseReview, {
      props: { board: b, release, identifiers: new Map() },
    })
    expect(view.get('.ic-review-group > summary').text()).toContain('准备和开工未跨班')
    const pairs = view.findAll('.ic-review-pair')
    expect(pairs[0]!.text()).toContain('原完工 12-22 03:00')
    expect(pairs[0]!.text()).toContain('现完工 12-22 08:30')
    expect(pairs[1]!.text()).toContain('原开工 12-21 22:00')
    expect(pairs[1]!.text()).toContain('现开工 12-21 22:15')
    expect(view.findAll('.ic-changed-field')).toHaveLength(3)
  })
  it('准备、开工跨班和工艺变更优先，续啤转在制可折叠，每个更改字段都可展开', () => {
    const rows = ['A', 'B', 'C', 'D', 'E', 'F'].map((id, i) => task(id, '旧07', i + 1))
    const b = board(rows)
    rows[0]!.slot!.prepare = '2026-12-22T08:00'
    rows[1]!.slot!.start = '2026-12-22T08:00'
    rows[2]!.slot!.prepare = '2026-12-22T01:05'
    for (const index of [3, 4]) {
      rows[index]!.status = '生产中'
      rows[index]!.slot!.change = '生产中'
      b.published![index]!.change = '续啤'
    }
    rows[4]!.material = 'PC'
    b.published![5]!.prepare = undefined
    const release = releaseDiff(b, []),
      snapshot = JSON.stringify(release)
    const g = reviewGroups(b, release)
    expect(g.priority.map((v) => v.row.id).sort()).toEqual(['A', 'B', 'E', 'F'])
    expect(g.running.map((v) => v.row.id)).toEqual(['D'])
    expect(g.local.map((v) => v.row.id)).toEqual(['C'])
    expect(JSON.stringify(release)).toBe(snapshot)
    const view = mount(ReleaseReview, {
      props: { board: b, release, identifiers: new Map() },
    })
    expect(view.findAll('.ic-review-item')).toHaveLength(6)
    expect(view.findAll('.ic-changed-field')).toHaveLength(
      release.changed.flatMap((d) => d.fields).length,
    )
    expect(view.get('.ic-review-group[open]').text()).toContain('原料')
  })
  it('按有效队列位置显示调机，保留部分发布的撤下、断位和失效选择', () => {
    const b = sample(),
      cover = b.rows.splice(1, 1)[0]!
    cover.machine = '新34'
    cover.rank = 22
    b.rows.push(cover)
    const all = reviewGroups(b, releaseDiff(b, []))
    expect(all.priority[0]?.route).toBe('旧07 第2位 → 新34 第2位')
    const subset = releaseDiff(b, ['B', 'missing'])
    const proof = JSON.stringify(subset)
    reviewGroups(b, subset)
    expect(JSON.stringify(subset)).toBe(proof)
    expect(subset.missing).toEqual(['missing'])
    expect(subset.unready.map((x) => x.row.id)).toEqual(['B'])
    expect(subset.removed.map((x) => x.id)).toEqual(['A', 'C'])
  })
})
