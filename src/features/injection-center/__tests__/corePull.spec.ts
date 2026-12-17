import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi, afterEach } from 'vitest'
import { http } from '@/lib/http'
import RecordPanel from '../RecordPanel.vue'
import Operations from '../Operations.vue'
import type { Board, Line } from '../model'

vi.mock('@/lib/http', () => ({ http: { get: vi.fn() } }))
afterEach(() => {
  vi.restoreAllMocks()
})
const line: Line = {
  id: '1',
  machine: '旧2',
  mold: 'MX',
  tool: 'MX',
  name: '胶件',
  bill: 'B1',
  sku: '',
  rank: 1,
  status: '已排',
  qty: 100,
  done: 0,
  left: 100,
  target: 100,
  source: '手工',
  owner: 'huaxing',
  coreRequirement: '尚未确认',
}
const board: Board = {
  version: 1,
  factory: 'huaxing',
  actor: '测试',
  source: '',
  at: '',
  anchor: '',
  daysOff: [],
  releases: 0,
  shift: { day: '2026-11-26', shift: '白班' },
  rates: {},
  machines: [{ id: '旧2', core: false, workshop: '旧车间' }],
  rows: [line],
  shots: [],
  shipments: [],
  tools: { MX: { mold: 'MX' } },
  labels: {},
  issues: [],
}
it('排机窗口确认抽芯后仅更新工模，保留机台并重新核对', async () => {
  const action = vi.fn().mockResolvedValue(true)
  const response = (level: string, coreIssue: string) => ({
    data: {
      logs: [],
      candidates: [
        {
          machine: '旧2',
          level,
          coreIssue,
          reasons: [coreIssue, '机模组合未核准'],
        },
      ],
    },
  })
  vi.mocked(http.get)
    .mockResolvedValueOnce(response('待核', '机台无抽芯功能，请确认工模是否需要抽芯'))
    .mockResolvedValueOnce(response('不可接', '工模需要抽芯，机台无抽芯功能'))
  const wrapper = mount(RecordPanel, {
    props: {
      line,
      day: board.shift.day,
      shift: '白班',
      entries: [],
      board,
      tab: '排机',
      action,
      busy: false,
    },
  })
  await flushPromises()
  expect(wrapper.get('.ic-core').text()).toContain('尚未确认')
  expect(wrapper.text()).not.toContain('核准此机模搭配')
  const dialog = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  const button = wrapper.findAll('.ic-core button').find((b) => b.text() === '确认需要抽芯')!
  await button.trigger('click')
  expect(action).not.toHaveBeenCalled()
  await button.trigger('click')
  expect(dialog).toHaveBeenCalledTimes(2)
  expect(action).toHaveBeenCalledWith('master', { mold: 'MX', values: { coreRequirement: '需要抽芯' } })
  const updated: Line = { ...line, coreRequirement: '需要抽芯' }
  await wrapper.setProps({ line: updated, board: { ...board, version: 2, rows: [updated] } })
  await flushPromises()
  expect(wrapper.findAll('.ic-core button')).toHaveLength(0)
  expect(wrapper.get<HTMLSelectElement>('[aria-label="目标机台"]').element.value).toBe('旧2')
  expect(wrapper.get('.ic-callout .risk').text()).toContain('机台无抽芯功能')
  expect(wrapper.get<HTMLButtonElement>('footer .primary').element.disabled).toBe(true)
  wrapper.unmount()
})

it('机台草稿不能随自动刷新覆盖新禁令，重选后仅提交修改项', async () => {
  const action = vi.fn().mockResolvedValue(true)
  const wrapper = mount(Operations, {
    props: {
      board: { ...board, machines: [{ id: '旧2', core: true, workshop: '旧车间' }] },
      factory: 'huaxing',
      mode: '基础资料',
      action,
      busy: false,
    },
  })
  const pick = () => wrapper.get('aside button:nth-child(2)').trigger('click')
  const edit = () =>
    wrapper
      .findAll('label')
      .find((x) => x.text().includes('车间'))!
      .get('input')
      .setValue('C车间')
  await pick()
  await edit()
  await wrapper.setProps({ board: { ...board, version: 2 } })
  expect(wrapper.get('[role=alert]').text()).toContain('重新选择')
  expect(wrapper.get<HTMLButtonElement>('button.primary').element.disabled).toBe(true)
  await wrapper.get('button.primary').trigger('click')
  expect(action).not.toHaveBeenCalled()
  await pick()
  expect(wrapper.get('[aria-label="机台抽芯能力"] option:checked').text()).toBe('无抽芯功能')
  await edit()
  await wrapper.get('button.primary').trigger('click')
  expect(action).toHaveBeenCalledWith('machine', { values: { id: '旧2', workshop: 'C车间' } })
  wrapper.unmount()
})
