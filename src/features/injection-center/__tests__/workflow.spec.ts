import { describe, expect, it } from 'vitest'
import {
  blockers,
  confirmedDelays,
  priorSlot,
  deliveryDays,
  exception,
  needsQueue,
  orders,
  proposal,
  productionImpact,
  recordTotals,
  reportable,
  publicationStatus,
  releaseDiff,
  roster,
  shiftCoverage,
  submission,
} from '../workflow'
import {
  pending,
  lineStatus,
  type Board,
  type Entry,
  type Handover,
  type Line,
  type Slot,
  type Shot,
} from '../model'

const day = '2026-12-12'
const shift = '白班'
const slot: Slot = {
  level: '可接',
  reasons: [],
  issues: [],
  blocked: false,
  change: '转模转色',
  setup: 122.4,
  late: 0,
  start: day + 'T08:00:00',
  end: day + 'T12:00:00',
  stock: '2026-12-15T12:00:00',
}
function row(id: string, override: Partial<Line> = {}): Line {
  return {
    id,
    name: id,
    bill: 'A',
    owner: 'huaxing',
    machine: '1',
    tool: id,
    mold: id,
    rank: 1,
    sku: '产品',
    status: '已排',
    qty: 600,
    done: 0,
    left: 600,
    target: 1200,
    source: '测试',
    rating: '14A',
    material: 'PP',
    due: '2026-12-17',
    slot,
    ...override,
  }
}
function board(...rows: Line[]): Board {
  return {
    version: 1,
    factory: 'huaxing',
    actor: '测试员',
    source: '',
    at: day + 'T08:00:00',
    anchor: '',
    daysOff: [],
    releases: 0,
    shift: { day, shift },
    rates: { '10A': [64.8, 36], '14A': [86.4, 36] },
    machines: [{ id: '1' }, { id: '2' }],
    rows,
    shots: [],
    shipments: [],
    tools: {},
    labels: {},
    issues: [],
  }
}
describe('班产与交接', () => {
  it('跨午夜回读只关联同一基准试算变差且最终核对一致的交期', () => {
    const early = { ...slot, end: '2026-12-12T23:59:24' }
    const next = { ...slot, end: '2026-12-13T00:00:24', late: 1 }
    const late = { ...next, late: 2 }
    const ids = ['clock', 'unrelated', 'later', 'changed', 'adjusted', 'waiting']
    const prior = new Map(ids.map((id) => [id, row(id, { slot: early })] as const))
    const saved = new Map(
      ids.map((id) => [id, row(id, { slot: id === 'later' ? late : next })] as const),
    )
    const estimates = {
      clock: { ...row('clock', { slot: next }), beforeSlot: next },
      later: { ...row('later', { slot: late }), beforeSlot: next },
      changed: { ...row('changed', { slot: late }), beforeSlot: early },
      adjusted: { ...row('adjusted', { slot: next, done: 299 }), beforeSlot: early },
      waiting: { ...row('waiting', { slot: next }), beforeSlot: null },
    }
    expect(priorSlot(prior.get('waiting'), estimates.waiting)).toBeUndefined()
    expect(
      productionImpact(prior, estimates, {}).following.find((d) => d.row.id === 'clock'),
    ).toMatchObject({ before: 1, after: 1, lost: false })
    expect([...confirmedDelays(prior, saved, estimates)]).toEqual([['later', 1]])
  })
  it('查漏按当班可录的明细逐格计算，录零有效，同班更正不重复计数', () => {
    const rows = [
      row('z'),
      row('a'),
      row('b'),
      row('c'),
      row('arch', { status: '已归档' }),
      row('external', { status: '外发' }),
    ]
    const confirmed = new Map([
      ['z白班', [0]],
      ['a白班', [100]],
      ['b夜班', [10]],
    ])
    const entry = (id: string, qty: number): Entry => ({
      id,
      day,
      shift,
      qty,
      mode: 'total',
      note: '纸表登记',
    })
    const edits = [
      entry('a', 10),
      entry('a', 0),
      entry('b', 0),
      { ...entry('c', 100), day: '2026-12-11' },
    ]
    expect(shiftCoverage(rows, day, shift, confirmed, edits)).toEqual({
      saved: 1,
      staged: 2,
      blank: 1,
      total: 4,
    })
    expect(shiftCoverage(rows, day, '夜班', confirmed, edits)).toEqual({
      saved: 1,
      staged: 0,
      blank: 3,
      total: 4,
    })
    expect(shiftCoverage([row('b')], day, shift, confirmed, [])).toEqual({
      saved: 0,
      staged: 0,
      blank: 1,
      total: 1,
    })
  })
  it('报产试算区分更正、完工和后单变化，风险优先，无法估算不算按期', () => {
    const rows = [
      row('a'),
      row('b', { left: -1, done: 601, status: '已完工', slot: undefined }),
      row('c'),
      row('d'),
      row('e', { slot: { ...slot, late: 2 } }),
      row('f'),
    ]
    const impact = productionImpact(
      new Map(rows.map((r) => [r.id, r])),
      {
        a: row('a', { status: '已完工', done: 600, left: 0, slot: undefined }),
        b: row('b', { done: 580, left: 20 }),
        c: row('c', { slot: { ...slot, end: day + 'T14:00:00' } }),
        d: row('d', { slot: { ...slot, end: day + 'T15:00:00', late: 2 } }),
        e: row('e', { slot: { ...slot, end: day + 'T11:00:00' } }),
        f: row('f', { slot: { ...slot, blocked: true, late: undefined } }),
      },
      { a: 600, b: -21 },
    )
    expect(impact).toMatchObject({
      finished: 1,
      reopened: 1,
      later: 2,
      earlier: 1,
      risk: 2,
      onTime: 1,
    })
    expect(impact.following.map((d) => d.row.id)).toEqual(['d', 'f', 'c', 'e'])
    expect(impact.following[1]).toMatchObject({ before: 0, after: undefined, uncertain: true })
    expect(impact.following[2]).toMatchObject({ lost: false, gained: false })
  })
  it('空白、零产量、替换和跨厂期初余额分开处理', () => {
    const data = board(row('A'))
    const value = (qty: number): Entry => ({
      id: 'A',
      qty,
      day,
      shift,
      note: '',
      mode: 'total',
    })
    const shot = (qty: number, factory = data.factory): Shot => ({
      id: 'id',
      line: 'A',
      qty,
      factory,
      day,
      shift,
      actor: '',
      stamp: '',
      note: '',
    })
    expect(recordTotals([], [value(0)], data)).toEqual([{ ...value(0), actual: 0 }])
    data.shots = [shot(580), shot(20), shot(300, 'huadeng'), { ...shot(5), shift: '夜班' }]
    const correction = recordTotals([], [value(550)], data)
    expect(correction).toEqual([{ ...value(-50), actual: 550 }])
    expect(submission(correction)).toEqual([value(550)])
    expect(recordTotals(correction, [value(600)], data)).toEqual([])
    expect(recordTotals(correction, [value(540)], data)).toEqual([{ ...value(-60), actual: 540 }])
  })
  it('恰好交班时完工仅归属上一班，精确到秒及带小数的时间不会重复列入', () => {
    const data = board(row('A'), row('B'), row('C'))
    data.published = [
      { ...row('A'), start: day + 'T04:00', end: day + 'T08:00:00' },
      { ...row('B'), start: day + 'T08:00:00', end: day + 'T20:00:00.000000' },
      { ...row('C'), start: day + 'T20:00', end: '2026-12-13T08:00:00' },
    ]
    expect([...roster(data, day, '白班')]).toEqual(['B'])
    expect([...roster(data, day, '夜班')]).toEqual(['C'])
    expect([...roster(data, '2026-12-13', '白班')]).toEqual([])
  })
  it('以北京时间 08 / 20 点为班界，计入跨班安装和提前下模，不显示仅有草稿的行', () => {
    const data = board(row('A'), row('B'), row('draft'))
    const event = (operation: Handover['operation'], stamp: string): Handover => ({
      operation,
      stamp,
      machine: '1',
      actor: '',
      ids: ['held'],
      fromTool: '',
      toTool: '',
      nextId: operation === 'up' ? 'held' : '',
    })
    data.handoverLog = [event('down', '2026-12-13T08:00:00'), event('up', '2026-12-11T18:00:00')]
    data.published = [
      { ...row('A'), start: day + 'T04:00', end: day + 'T08:00' },
      { ...row('B'), start: day + 'T20:00', end: '2026-12-13T08:00' },
    ]
    expect([...roster(data, day, shift)]).toEqual(['held'])
    expect(roster(data, day, '夜班')).toEqual(new Set(['B', 'held']))
    expect(roster(data, '2026-12-13', '白班')).toEqual(new Set(['held']))
    expect(roster(data, '2026-12-13', '夜班').size).toBe(0)
  })
})
describe('只展示需要人工处理的变化', () => {
  it('按各自交期找出最长迟期的工模，完工、待排、缺资料的明细不伪造交期', () => {
    const days = (late: number) => ({ ...slot, late })
    const rows = [
      row('first', { slot: days(1) }),
      row('bad', { missingMaster: true, slot: days(6) }),
      row('unknown', { slot: { ...days(4), blocked: true } }),
      row('waiting', { machine: '', status: '待排', slot: undefined }),
      row('finished', { status: '已完工', left: 0, done: 600, slot: days(12) }),
      row('last', { slot: days(3), due: '2026-12-18' }),
    ]
    expect(rows.map(deliveryDays)).toEqual([1, undefined, undefined, undefined, undefined, 3])
    const [summary] = orders(rows)
    expect(summary).toMatchObject({ late: 3, unknown: 3, left: 3000 })
    expect(summary!.lateLines.map((r) => r.id)).toEqual(['last', 'first'])
  })
  it('足数和超啤都完工，超出量不进入异常，也不能抵掉塑胶仓新提的补啤', () => {
    const original = row('a', {
      qty: 16000,
      done: 16200,
      left: -200,
      status: '已完工',
      slot: undefined,
    })
    const data = board(original)
    expect(lineStatus(original)).toBe('已完工')
    expect(exception(original)).toBe(false)
    expect(blockers(data)).toEqual([])
    expect(reportable(original)).toBe(true)
    expect(orders([original])[0]).toMatchObject({ left: 0, done: 16200 })
    const extra = row('b', {
      qty: 30,
      left: 30,
      done: 0,
      supplementOf: 'a',
      supplementReason: '少件',
    })
    expect(orders([original, extra])[0]).toMatchObject({
      left: 30,
      qty: 16030,
      additional: 30,
      done: 16200,
    })
    expect(orders([original, { ...extra, done: 30, left: 0, status: '已完工' }])[0]?.left).toBe(0)
    data.releaseHolds = ['a']
    expect(blockers(data).map((issue) => issue.action)).toEqual(['发布'])
  })
  it('同一单按来源厂区分开，分批交货不混用日期，超啤不抹去另一行欠数', () => {
    const data = [
      row('a', { left: -80, done: 680 }),
      row('b', { left: 10, done: 590, due: '2026-12-20' }),
      row('loan', { owner: 'huadeng' }),
    ]
    const summary = orders(data)
    expect(summary).toHaveLength(2)
    expect(summary[0]).toMatchObject({
      done: 1270,
      left: 10,
      due: '2026-12-17',
      finalDue: '2026-12-20',
    })
  })
  it('同单完工归档后仍保留整单合计，已撤下的安排提示重新发布', () => {
    const finished = row('f', {
      done: 600,
      left: 0,
      status: '已归档',
      slot: undefined,
    })
    expect(orders([finished])).toEqual([])
    const data = board(finished, row('b'))
    data.releaseHolds = ['b']
    expect(orders(data.rows)[0]).toMatchObject({
      qty: 1200,
      left: 600,
      done: 600,
    })
    expect(blockers(data)[0]?.action).toBe('发布')
  })
  it('99 条缺机安时长只产生一个补录入口，库存单不会进入待排', () => {
    const data = board(...Array.from({ length: 99 }, (_, i) => row(String(i), { rating: '40A' })))
    data.rows.push(row('known', { rating: '10A两边抽芯' }))
    const inventory = row('held', {
      status: '待核',
      inventoryReview: true,
      machine: '',
    })
    data.rows.push(inventory)
    const groups = blockers(data)
    expect(groups).toHaveLength(2)
    expect(groups[0]).toMatchObject({ action: '日历', key: '40A' })
    expect(groups[0]?.rows).toHaveLength(99)
    expect(needsQueue(inventory)).toBe(false)
    expect(reportable(row('legacy', { inventoryReview: true }))).toBe(false)
  })
  it('发布以实际准备总时长对比，正确列出撤下、断序和未排机任务', () => {
    const a = { ...row('a'), setup: 86.4 },
      b = row('b', { rank: 2 }),
      c = row('c', { machine: '', slot: undefined })
    const data = board(a, b, c)
    data.published = [
      { ...a, ...slot },
      { ...b, ...slot },
    ]
    expect(releaseDiff(data, []).changed).toEqual([])
    const only = releaseDiff(data, ['b', 'c'])
    expect(only.unready.map((x) => x.row.id)).toEqual(['b'])
    expect(only.removed.map((x) => x.id)).toEqual(['a'])
    expect(only.missing).toEqual(['c'])
    a.material = 'ABS'
    expect(releaseDiff(data, []).changed.map((x) => x.row.id)).toEqual(['a'])
  })
  it('变更逐项显示前后值，交期风险独立列出，无变化的机台和机序不打扰核对', () => {
    const r = row('a')
    const data = board(r)
    data.labels = { material: '用料', end: '预计完工' }
    data.published = [{ ...r, ...slot }]
    data.releases = 0
    expect(publicationStatus(data)).toBe('尚未发布')
    data.releases = 7
    expect(publicationStatus(data)).toBe('已发布')
    r.material = 'ABS'
    expect(publicationStatus(data)).toBe('有未发布调整')
    expect(releaseDiff(data, []).changed[0]?.fields).toEqual([
      { key: 'material', label: '用料', before: 'PP', after: 'ABS' },
    ])
    r.material = 'PP'
    r.special = '严禁加水口料'
    expect(releaseDiff(data, []).changed[0]?.fields).toEqual([
      { key: 'special', label: '特别注明', before: '—', after: '严禁加水口料' },
    ])
    r.special = ''
    r.slot = { ...slot, end: '2027-12-12T12:00:00', late: 360 }
    expect(publicationStatus(data)).toBe('预计时间有变')
    const result = releaseDiff(data, [])
    expect(result.late).toEqual([r])
    expect(result.changed[0]?.fields).toEqual([
      {
        key: 'end',
        label: '预计完工',
        before: '2026-12-12 12:00',
        after: '2027-12-12 12:00',
      },
    ])
  })
  it('提前下模的订单重新试排后显示新位置，取消试排不污染原单', () => {
    const a = row('a', { detached: day, slot: undefined }),
      b = row('b', { machine: '2' })
    expect(needsQueue(a)).toBe(true)
    expect(lineStatus(a)).toBe('待重排')
    const result = proposal(board(a, b), {
      moves: [{ machine: '2', ids: ['a'], before: 'b' }],
      diff: [{ id: 'a', new: slot }],
      skipped: [],
      previous: [],
      next: [],
    })
    expect(result.map((r) => r.id)).toEqual(['a', 'b'])
    expect(result[0]?.machine).toBe('2')
    expect(pending(result[0]!)).toBe(false)
    expect(a.detached).toBe(day)
  })
  it('移走队首后，下一单以服务端试算的在制状态为准，原排期仍不变', () => {
    const a = row('a')
    const b = row('b', { rank: 2, done: 30, left: 570 })
    const result = proposal(board(a, b), {
      moves: [{ ids: ['a'], machine: '2' }],
      diff: [{ id: 'b', new: { ...slot, change: '生产中', setup: 0 } }],
      skipped: [],
      previous: [],
      next: [],
    })
    expect(result.find((item) => item.id === 'b')?.status).toBe('生产中')
    expect(b.status).toBe('已排')
  })
})
