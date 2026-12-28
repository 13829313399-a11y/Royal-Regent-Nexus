import { flushPromises, mount } from '@vue/test-utils'
import { describe, it, expect, vi } from 'vitest'
import { defineComponent } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { http } from '@/lib/http'
import Workspace from '../Workspace.vue'
import { releaseDiff } from '../workflow'
import { trialLabels } from '../changeover'
import MachineOverview from '../MachineOverview.vue'
import OrderProgress from '../OrderProgress.vue'
import {
  availability,
  changeTime,
  shortChangeTime,
  deliveryText,
  deliveryTitle,
  draftMarks,
  queueInfo,
  queueState,
  relatedRows,
  stationGroups,
  transition,
} from '../overview'
import type { Board, Line, Slot } from '../model'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn(), post: vi.fn() }, getApiErrorMessage: String }))
const station = { id: '新01', rating: '14A', workshop: '新车间' }
const slot: Slot = {
  level: '可接',
  blocked: false,
  reasons: [],
  issues: [],
  change: '转模转色',
  setup: 122.4,
  late: 0,
  start: '2026-12-18T10:00:00',
  end: '2026-12-19T08:10:00',
  stock: '2026-12-22T08:10:00',
}
function task(id: string, edit: Partial<Line> = {}): Line {
  return {
    id,
    bill: 'P11',
    owner: 'huaxing',
    machine: station.id,
    mold: 'MX-' + id,
    name: '外壳' + id,
    tool: '工具' + id,
    sku: id,
    rank: 1,
    qty: 1000,
    done: 0,
    left: 1000,
    target: 2400,
    material: 'PP',
    status: '已排',
    source: '示例',
    due: '2026-12-23',
    slot,
    ...edit,
  }
}
function board(rows: Line[], released: Line[] = []): Board {
  return {
    factory: 'huaxing',
    actor: '排期员',
    version: 13,
    source: '示例',
    at: slot.start!,
    anchor: '',
    daysOff: [],
    releases: released.length ? 10 : 0,
    shift: { day: '2026-12-18', shift: '白班' },
    rates: {},
    machines: [station, { id: '旧07' }],
    rows,
    shots: [],
    shipments: [],
    tools: {},
    issues: [],
    labels: { material: '原料' },
    published: released.map((r) => ({ ...r, ...r.slot })),
  }
}
const delayed = task('19', {
  rank: 19,
  due: '2026-12-22',
  slot: {
    ...slot,
    late: 2,
    end: '2026-12-21T18:00:00',
    stock: '2026-12-24T18:00:00',
  },
})
const longQueue = [
  ...Array.from({ length: 18 }, (_, i) => task(String(i + 1), { rank: i + 1 })),
  delayed,
]

describe('机台总览', () => {
  it('命中第十九条时保留真实前两条和全队列的空闲时间、迟交数', () => {
    const result = stationGroups([{ key: station.id, m: station, rows: [delayed] }], longQueue)[0]!
    expect(result.first?.id).toBe('1')
    expect(result.next?.id).toBe('2')
    expect(result.queue).toHaveLength(19)
    expect(result.rows).toEqual([delayed])
    expect(result.late).toEqual([delayed])
    expect(availability(station, result)).toBe('12-21 18:00')
  })
  it('不将待排、暂停、脱离机台、已完工或归档的任务误标为首单', () => {
    const waiting = task('待排', {
      machine: '',
      status: '待排',
      slot: undefined,
    })
    const paused = task('暂停', { status: '暂停', slot: undefined })
    const off = task('重排', { detached: '已下模', slot: undefined })
    const only = task('唯一')
    const rows = [
      waiting,
      paused,
      off,
      task('超啤', { done: 1050, left: 0 }),
      task('历史', { status: '已归档' }),
      only,
    ]
    const result = stationGroups(
      [{ key: station.id, m: station, rows: [paused, off, only] }],
      rows,
    )[0]!
    expect(result.queue).toEqual([only])
    expect(result.next).toBeUndefined()
    expect(result.checks).toEqual([paused, off])
    expect(queueState(off)).toBe('待重排')
  })
  it('暂停使用、缺少时间、空机与允许开机的时间分别呈现', () => {
    const hold = task('待核', {
      slot: {
        ...slot,
        blocked: true,
        level: '不可接',
        issues: ['机台不可接'],
        end: undefined,
        stock: undefined,
        late: 3,
      },
    })
    const info = queueInfo([hold, delayed])
    expect(info.checks).toEqual([hold])
    expect(info.late).toEqual([delayed])
    expect(queueState(hold)).toBe('机台不符')
    expect(availability(station, info)).toBe('时间待核')
    expect(availability({ ...station, stopped: true }, info)).toBe('暂停使用')
    expect(availability(station, queueInfo([]))).toBe('—')
    expect(availability({ ...station, available: slot.end }, queueInfo([]))).toBe(
      '可用 12-19 08:10',
    )
  })
  it('准备时长区分零分钟和待核，生产中不重复展示转模', () => {
    expect(changeTime(delayed)).toBe('122.4 分钟')
    expect(shortChangeTime(delayed)).toBe('约2小时2分')
    expect(shortChangeTime(task('m', { slot: { ...slot, setup: 59.9 } }))).toBe('约1小时')
    expect(
      shortChangeTime(task('u', { slot: { ...slot, setup: 0, issues: ['缺转模时长'] } })),
    ).toBe('时长待核')
    expect(transition(delayed)).toBe('转模＋转色')
    expect(changeTime(task('a', { slot: { ...slot, setup: 0, change: '续啤' } }))).toBe('0 分钟')
    expect(changeTime(task('b', { slot: { ...slot, setup: 0, issues: ['缺转模时长'] } }))).toBe(
      '时长待核',
    )
    expect(transition(task('c', { slot: { ...slot, change: '生产中' } }))).toBe('')
  })
  it('使用服务端入库与迟期结果，交货当天入库按时，时间未知不误判', () => {
    expect(deliveryText(delayed)).toBe('晚 2 天')
    expect(deliveryTitle(delayed)).toContain('预计入库 12-24 18:00（完工后 3 天）')
    expect(deliveryText(task('t', { due: '2026-12-22' }))).toBe('当天入库')
    expect(deliveryText(task('ok'))).toBe('')
    expect(deliveryText(task('u', { due: undefined }))).toBe('')
    expect(deliveryText(task('x', { slot: { ...slot, late: 4, blocked: true } }))).toBe('')
  })
  it('能力待核时即使已有试算迟期，也不计入总览或发布预览的迟交数', () => {
    const unchecked = { ...delayed, slot: { ...delayed.slot!, level: '待核' } }
    const result = releaseDiff(board([unchecked]), [])
    expect(result.unready).toHaveLength(1)
    expect(result.late).toHaveLength(0)
    expect(queueInfo([unchecked]).late).toHaveLength(0)
    expect(deliveryText(unchecked)).toBe('')
  })
  it('只有容易混淆的同模同单标出货号，调动前后仍能识别', () => {
    const a = task('a', { sku: 'A', name: '锁扣' })
    const c = { ...a, id: 'c', sku: 'C', rank: 2 }
    const b = task('b', { name: '锁扣', color: '红色' })
    const labels = trialLabels([a, c, b])
    expect([...labels.values()]).toEqual(['货号 A', '货号 C'])
    const diff = draftMarks(
      board(
        [
          { ...c, rank: 1 },
          { ...a, rank: 2 },
        ],
        [a, c],
      ),
      labels,
    )
    expect(diff.machines.get(station.id)).toEqual([
      'MX-a 货号 C · 新01 第 2 位 → 新01 第 1 位',
      'MX-a 货号 A · 新01 第 1 位 → 新01 第 2 位',
    ])
  })
  it('同工模保留不同实物和原料，同单限定来源厂区，包括完工明细', () => {
    const source = task('a'),
      copy = task('b', { mold: ' mx-A ', material: 'ABS', owner: 'huakang_b' })
    const done = task('c', { left: 0, status: '已完工', slot: undefined })
    const rows = [source, copy, done, task('d', { status: '已归档', mold: source.mold })]
    expect(relatedRows(rows, source, 'mold')).toEqual([source, copy])
    expect(relatedRows(rows, source, 'bill')).toEqual([source, done])
  })
})

describe('相对已发布的调整', () => {
  it('只有时间滚动、产量变化或正常完工时不打蓝点', () => {
    const a = task('a'),
      b = task('b', { rank: 3 })
    const started = task('b', {
      rank: 1,
      status: '生产中',
      done: 100,
      left: 900,
      slot: { ...slot, setup: 0, change: '生产中', start: slot.end },
    })
    const rows = [{ ...a, left: 0, status: '已完工', slot: undefined }, started]
    expect(draftMarks(board(rows, [a, b])).machines.size).toBe(0)
    expect(draftMarks(board([a])).lines.size).toBe(0)
    expect(
      draftMarks(board([{ ...a, slot: { ...slot, end: delayed.slot!.end } }], [a])).lines.size,
    ).toBe(0)
  })
  it('跨机同时标明调出和调入，位次按实际在排队列计算，含原料变化', () => {
    const a = task('a', { rank: 3 })
    const b = task('b', { rank: 5 })
    const c = task('c', { machine: '旧07' })
    const moved = { ...b, machine: '旧07', rank: 4, material: 'ABS' }
    const marks = draftMarks(board([a, c, moved], [b, c, a]))
    expect(marks.lines.get(b.id)).toBe('新01 第 2 位 → 旧07 第 2 位 · 原料 PP → ABS')
    expect(marks.machines.get('旧07')).toEqual(marks.machines.get('新01'))
    expect(marks.lines.has(a.id)).toBe(false)
    expect(draftMarks(board([a, c, moved], [a, c, moved])).lines.size).toBe(0)
  })
  it('同机换序、新增、整机撤下仍可查到改动', () => {
    const a = task('a'),
      b = task('b', { rank: 2 }),
      c = task('c', { machine: '旧07' })
    const marks = draftMarks(
      board([{ ...b, rank: 1 }, { ...a, rank: 2 }, task('d', { rank: 5 })], [a, b, c]),
    )
    expect(marks.lines.get('a')).toContain('第 1 位 → 新01 第 2 位')
    expect(marks.lines.get('d')).toBe('新增至 新01 第 3 位')
    expect(marks.machines.get('旧07')).toEqual(['MX-c · 已从 旧07 第 1 位撤下'])
  })
})

describe('从机台到明细', () => {
  it('收起时一台机器一行，迟交直达整条队列，展开后只允许拖动可调整的明细', async () => {
    const rows = [task('1', { status: '生产中' }), task('2', { locked: true }), delayed]
    const data = board(rows)
    const view = mount(MachineOverview, {
      props: {
        board: data,
        groups: [
          { key: station.id, m: station, rows },
          { key: '旧07', m: { id: '旧07' }, rows: [] },
        ],
        marks: draftMarks(data),
        identifiers: new Map<string, string>(),
        linked: new Set<string>(),
        selected: [],
        over: '',
        searchKey: '',
        expanded: new Set<string>(),
        'onUpdate:expanded': (keys: Set<string>) => void view.setProps({ expanded: keys }),
      },
    })
    expect(view.findAll('.ic-rack-row')).toHaveLength(2)
    expect(view.findAll('.ic-queued')).toHaveLength(0)
    await view.get('.ic-late-link').trigger('click')
    expect(view.emitted('delivery')).toEqual([[[delayed]]])
    expect(view.emitted('update:expanded')).toBeUndefined()
    await view.get('.ic-rack-station button').trigger('click')
    expect(view.findAll('.ic-queued')).toHaveLength(3)
    expect(view.findAll('.ic-queued [draggable="true"]')).toHaveLength(1)
    await view.get('.ic-queued [draggable="true"]').trigger('click')
    expect(view.emitted('details')).toEqual([[delayed, '排机']])
    await view.get('.ic-rack-station button').trigger('click')
    expect(view.find('.ic-queued').exists()).toBe(false)
    await view.setProps({ searchKey: 'MX-1' })
    await view.get('.ic-rack-station button').trigger('click')
    expect(view.find('.ic-queued').exists()).toBe(false)
    await view.setProps({ searchKey: 'MX-19' })
    expect(view.find('.ic-queued').exists()).toBe(true)
    view.unmount()
  })
  it('按机台打开交期检查，优先展示所点明细，整单汇总保留其他机台，不混入同号外厂单', () => {
    const same = task('same', { machine: '旧07' })
    const outside = task('outside', { owner: 'huakang_b' })
    const view = mount(OrderProgress, {
      props: {
        board: board([same, outside, delayed]),
        visible: true,
        busy: false,
        focusLines: [delayed],
      },
    })
    expect(view.findAll('.ic-order-link')).toHaveLength(1)
    expect(view.findAll('.ic-order-sub')).toHaveLength(2)
    expect(view.get('.ic-order-sub').text()).toContain('MX-19')
    expect(view.get('.ic-focus-order').text()).toContain('晚 2 天')
    expect(view.text()).toContain('比选排法')
    view.unmount()
  })
  it('切换时间轴、筛选和临时待排池后保留队列第三条的勾选，避免发布范围扩大', async () => {
    const rows = [
      ...longQueue.slice(0, 3),
      task('p', { status: '待排', machine: '', slot: undefined }),
    ]
    vi.mocked(http.get).mockResolvedValue({ data: board(rows) })
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', component: Workspace, props: { factory: 'huaxing' } },
        { path: '/modules/production', component: defineComponent({ template: '<div/>' }) },
      ],
    })
    await router.push('/')
    const view = mount(defineComponent({ template: '<router-view/>' }), {
      global: { plugins: [router] },
    })
    try {
      await flushPromises()
      await view.get('.ic-rack-station button').trigger('click')
      const third = () => view.get<HTMLInputElement>('[data-line="3"] input[type=checkbox]')
      await third().setValue(true)
      await view.get('[aria-label="切换时间轴"]').trigger('click')
      expect(view.get('.ic-selectbar').text()).toContain('1 条未显示')
      await view.get('[aria-label="切换表格"]').trigger('click')
      expect(third().element.checked).toBe(true)
      await view.get('.ic-pool-toggle').trigger('click')
      expect(view.find('.ic-selectbar').exists()).toBe(false)
      await view.get('.ic-pool-toggle').trigger('click')
      expect(third().element.checked).toBe(true)
      await view.get('[aria-label="搜索订单"]').setValue('MX-1')
      expect(view.get('.ic-selectbar').text()).toContain('1 条未显示')
      await view.get('.ic-selectbar .warn').trigger('click')
      expect(third().element.checked).toBe(true)
      expect(http.post).not.toHaveBeenCalled()
    } finally {
      view.unmount()
      vi.resetAllMocks()
    }
  })
})
