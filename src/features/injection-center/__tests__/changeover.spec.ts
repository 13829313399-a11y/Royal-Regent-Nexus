import { mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import RecordPanel from '../RecordPanel.vue'
import type { Board, Line, Slot } from '../model'

vi.mock('@/lib/http', () => ({ http: { get: async () => ({ data: { logs: [], candidates: [] } }) } }))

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
  times: { setup?: number; wash?: number } = {},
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
    rates: { '14A': [86.4, 36], '24A': [100.8, 48.24] },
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
  return { w, input, save, action }
}

it('按工模机安显示本厂标准，不把自动值提交成本单覆盖值', async () => {
  const { w, input, save, action } = render()
  expect(input('setup').element.value).toBe('86.4')
  expect(input('wash').element.value).toBe('36')
  expect(input('setup').element.readOnly).toBe(true)
  expect(w.get('.ic-timing-head').text()).toContain('转模转色 · 122.4 分钟')
  await w
    .findAll('label')
    .find((l) => l.text() === '备注')!
    .get('input')
    .setValue('复模')
  await save()
  expect(action).toHaveBeenCalledWith('order', { id: 'o1', values: { note: '复模' } })
  w.unmount()
})

it.each([
  ['转色', 36],
  ['转模', 86.4],
  ['续啤', 0],
  ['生产中', 0],
] as const)('本单%s时直接显示排期引擎的准备分钟', (change, setup) => {
  const { w, input } = render('14A两边抽芯', { change, setup })
  expect(input('setup').element.value).toBe('86.4')
  expect(w.get('.ic-timing-head').text()).toContain(change + ' · ' + setup + ' 分钟')
  w.unmount()
})

it('手动只影响调整的字段，恢复自动清除已保存的临时值', async () => {
  const { w, input, save, action } = render('14A', { setup: 116 }, { setup: 80 })
  expect(input('setup').element.value).toBe('80')
  await w.get('[aria-label="恢复自动转模时间"]').trigger('click')
  expect(input('setup').element.value).toBe('86.4')
  await w.get('[aria-label="调整本单转色时间"]').trigger('click')
  await input('wash').setValue('31.5')
  expect(w.get('.ic-timing-head').text()).toContain('保存后重新计算')
  await save()
  expect(action).toHaveBeenCalledWith('order', { id: 'o1', values: { setup: '', wash: '31.5' } })
  w.unmount()
})

it('缺少标准可以试算，缺项不能显示成零或部分合计；改机安后自动匹配', async () => {
  const { w, input } = render('10A', { setup: 0, blocked: true, issues: ['缺转模时长', '缺转色时长'] })
  expect(input('setup').element.readOnly).toBe(false)
  expect(w.get('.ic-timing-head').text()).toContain('缺转模时长、缺转色时长')
  expect(w.get('.ic-timing').text()).toContain('发布前')
  await w
    .findAll('label')
    .find((l) => l.text() === '机安')!
    .get('input')
    .setValue('24a')
  expect(input('setup').element.value).toBe('100.8')
  expect(input('wash').element.value).toBe('48.24')
  expect(w.get('.ic-timing-head').text()).not.toContain('0 分钟')
  w.unmount()
})
