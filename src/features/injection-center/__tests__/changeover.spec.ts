import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import RecordPanel from '../RecordPanel.vue'
import Operations from '../Operations.vue'
import { rateCode, raw, type Board, type Line, type Slot } from '../model'

vi.mock('@/lib/http', () => ({
  http: { get: async () => ({ data: { logs: [], candidates: [] } }) },
}))

const baseSlot: Slot = {
  level: '待核',
  reasons: [],
  issues: [],
  blocked: false,
  change: '转模转色',
  setup: 122.4,
}
function render(
  rating = '14A',
  slot: Partial<Slot> | null = {},
  times: { setup?: number; wash?: number; locked?: boolean } = {},
) {
  const line: Line = {
    id: 'o1',
    bill: 'b1',
    mold: 'M1',
    tool: 'M1',
    name: '测试件',
    sku: '',
    rank: 1,
    status: '已排',
    machine: '旧11',
    qty: 1000,
    done: 0,
    left: 1000,
    target: 500,
    source: '手工',
    owner: 'huaxing',
    rating,
    slot: slot ? { ...baseSlot, ...slot } : undefined,
    ...times,
  }
  const board: Board = {
    version: 1,
    factory: 'huaxing',
    actor: 'test',
    source: '',
    at: '',
    anchor: '',
    daysOff: [],
    releases: 0,
    issues: [],
    shift: { day: '2026-11-26', shift: '白班' },
    rows: [line],
    shots: [],
    shipments: [],
    tools: { M1: { mold: 'M1' } },
    labels: { note: '备注', rating: '机安' },
    machines: [{ id: '旧11', rating: '24A' }],
    rates: {
      '10A': [64.8, 36],
      '12A': [64.8, 36],
      '14A': [86.4, 36],
      '24A': [100.8, 48.24],
    },
  }
  const action = vi.fn().mockResolvedValue(true)
  const w = mount(RecordPanel, {
    props: {
      line,
      board,
      day: board.shift.day,
      shift: '白班',
      entries: [],
      tab: '编辑',
      action,
      busy: false,
    },
  })
  const input = (key: string) => w.get<HTMLInputElement>('#ic-time-' + key)
  const save = () => w.get('footer button.primary').trigger('click')
  const expand = () => w.get('[aria-label="调整本单准备时间"]').trigger('click')
  return { w, input, save, action, expand, board }
}

it('主表和打印只展示完整的准备时间，续啤保留零，纯数字不会推测机安', () => {
  const { board, w } = render('10A', null, { setup: 23 })
  const line = board.rows[0]!
  expect(rateCode(10)).toBe('10')
  expect(rateCode('10.0Ａ')).toBe('10A')
  expect(raw(line, 'setup')).toBeUndefined()
  for (const setup of [0, 77]) {
    const slot = { ...baseSlot, setup, blocked: true, issues: ['缺转色时长'] }
    expect(raw({ ...line, slot }, 'setup')).toBeUndefined()
  }
  const slot = { ...baseSlot, change: '续啤', setup: 0 }
  expect(raw({ ...line, slot }, 'setup')).toBe(0)
  w.unmount()
})

it('默认只显示准备时间和实际分项，展开后保存不会把标准值当作本单覆盖', async () => {
  const { w, input, save, action, expand } = render()
  const result = w.get('.ic-timing-head').text()
  expect(result).toContain('122.4 分钟')
  expect(result).toContain('转模 86.4 + 转色 36')
  expect(result).toContain('自动计算')
  expect(w.find('.ic-timing input').exists()).toBe(false)
  await expand()
  expect(input('setup').element.value).toBe('')
  expect(input('setup').attributes('placeholder')).toBe('自动 86.4')
  expect(input('wash').attributes('placeholder')).toBe('自动 36')
  await w
    .findAll('label')
    .find((l) => l.text() === '备注')!
    .get('input')
    .setValue('复模')
  await save()
  expect(action).toHaveBeenCalledWith('order', {
    id: 'o1',
    values: { note: '复模' },
  })
  w.unmount()
})

it.each([
  ['转色', 36],
  ['转模', 86.4],
  ['续啤', 0],
  ['生产中', 0],
] as const)('本单%s时直接显示排期引擎的准备分钟', (change, setup) => {
  const { w } = render('14A两边抽芯', { change, setup })
  expect(w.get('.ic-timing-head').text()).toContain(setup + ' 分钟')
  expect(w.get('.ic-timing-head').text()).toContain(change)
  expect(w.get('.ic-timing-head').text()).not.toContain(' + ')
  w.unmount()
})

it('待排的 10A 不提示待补，也不预扣两项时长，排机后跟随实际顺序', async () => {
  const { w, expand, input } = render('10A', null)
  expect(w.get('.ic-timing').text()).toContain('排机后自动计算')
  expect(w.get('.ic-timing').text()).not.toMatch(/待补|试算|分钟/)
  expect(w.find('.ic-timing input').exists()).toBe(false)
  await w.setProps({
    line: {
      ...w.props('line')!,
      rating: '10A两边抽芯',
      slot: { ...baseSlot, setup: 100.8 },
    },
  })
  expect(w.get('.ic-timing').text()).toContain('100.8 分钟')
  expect(w.get('.ic-timing').text()).toContain('转模 64.8 + 转色 36')
  await expand()
  expect(input('setup').attributes('placeholder')).toBe('自动 64.8')
  expect(input('wash').attributes('placeholder')).toBe('自动 36')
  await w.setProps({
    line: {
      ...w.props('line')!,
      slot: { ...baseSlot, change: '转色', setup: 36 },
    },
  })
  expect(w.get('.ic-timing-head').text()).not.toContain('64.8')
  await w.setProps({
    line: {
      ...w.props('line')!,
      slot: { ...baseSlot, change: '续啤', setup: 0 },
    },
  })
  expect(w.get('.ic-timing-head').text()).toContain('0 分钟')
  w.unmount()
})

it('手动只影响调整的字段，恢复自动清除已保存的临时值', async () => {
  const { w, input, save, action, expand } = render('14A', { setup: 116 }, { setup: 80 })
  expect(w.get('.ic-timing-head').text()).toContain('转模 80 + 转色 36')
  expect(w.get('.ic-timing-head').text()).toContain('本单调整')
  await expand()
  expect(input('setup').element.value).toBe('80')
  await w.get('[aria-label="恢复自动转模时间"]').trigger('click')
  expect(input('setup').element.value).toBe('')
  expect(input('setup').attributes('placeholder')).toBe('自动 86.4')
  await input('wash').setValue('31.5')
  expect(w.get('.ic-timing-head').text()).toContain('保存后自动重算')
  await w.get('[aria-label="收起时长调整"]').trigger('click')
  expect(w.find('.ic-timing input').exists()).toBe(false)
  expect(w.get('.ic-timing-head').text()).toContain('本单调整')
  await save()
  expect(action).toHaveBeenCalledWith('order', {
    id: 'o1',
    values: { setup: '', wash: '31.5' },
  })
  w.unmount()
})

it('缺少标准可以试算，缺项不能显示成零或部分合计；共享工模更正后自动匹配', async () => {
  const { w, input, expand } = render('40A', {
    setup: 0,
    blocked: true,
    issues: ['缺转模时长', '缺转色时长'],
  })
  expect(w.find('.ic-timing input').exists()).toBe(false)
  await expand()
  expect(input('setup').attributes('placeholder')).toBe('仅供试算')
  expect(w.get('.ic-timing-head').text()).toContain('缺转模时长、缺转色时长')
  expect(w.get('.ic-timing').text()).toContain('发布前')
  expect(w.findAll('label').some((l) => l.text() === '机安')).toBe(false)
  await w.setProps({
    line: { ...w.props('line')!, rating: '24A', slot: undefined },
  })
  expect(input('setup').attributes('placeholder')).toBe('自动 100.8')
  expect(input('wash').attributes('placeholder')).toBe('自动 48.24')
  expect(w.get('.ic-timing-head').text()).not.toContain('0 分钟')
  w.unmount()
})

it('错误时长不能保存，清空可恢复。锁定订单没有调整按钮', async () => {
  const { w, expand, input, action, save } = render('10A', { setup: 100.8 })
  await expand()
  for (const bad of ['0', '-5', '10A', '10081']) {
    await input('setup').setValue(bad)
    expect(input('setup').attributes('aria-invalid')).toBe('true')
    expect(w.get('[role=alert]').text()).toContain('分钟')
    await save()
    expect(action).not.toHaveBeenCalled()
  }
  await input('setup').setValue('')
  expect(w.get('.ic-timing-head').text()).toContain('100.8 分钟')
  expect(w.get('footer button.primary').attributes('disabled')).toBeUndefined()
  w.unmount()
  const { w: readonly } = render('14A', {}, { locked: true })
  expect(readonly.find('.ic-timing button').exists()).toBe(false)
  expect(readonly.get('.ic-timing-head').text()).toContain('122.4 分钟')
  readonly.unmount()
})

it('排期基准只读显示 10A 四厂统一值，修改日历不会提交时长，其他机安仍可补齐', async () => {
  const { w, board, action } = render()
  w.unmount()
  const calendar = mount(Operations, {
    props: {
      board,
      factory: board.factory,
      mode: '日历',
      initialRating: '10A',
      action,
      busy: false,
    },
  })
  expect(calendar.get('details').attributes('open')).toBeDefined()
  expect(calendar.text()).toContain('10A 四厂统一，转模 64.8 分钟，转色 36 分钟')
  expect(calendar.findAll('input[type=number]')).toHaveLength(0)
  await calendar.get('input[list]').setValue('10.0ａ')
  await calendar.get('footer button').trigger('click')
  expect(action).toHaveBeenLastCalledWith('calendar', {
    daysOff: [],
    anchor: '',
  })
  await calendar.get('input[list]').setValue('40A')
  const inputs = calendar.findAll('input[type=number]')
  await inputs[0]!.setValue('120')
  expect(calendar.get('footer button').attributes('disabled')).toBeDefined()
  expect(calendar.get('[role="alert"]').text()).toContain('请补齐')
  await inputs[1]!.setValue('60')
  await calendar.get('footer button').trigger('click')
  expect(action).toHaveBeenLastCalledWith('calendar', {
    daysOff: [],
    anchor: '',
    rating: '40A',
    setup: 120,
    wash: 60,
  })
  calendar.unmount()
})
