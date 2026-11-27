import { expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import MachineQueueCompare from '../MachineQueueCompare.vue'
import type { Job } from '../scheduleTypes'
import type { PlanningApi } from '@/api/injectionPlanning'

function job(code: string, machine: string): Job {
  return {
    demand_id: code,
    code,
    machine_id: machine,
    machine,
    mold_id: 'M-' + code,
    mold: 'M-' + code,
    candidate_id: null,
    process_version: 'p1',
    sequence: 1,
    locked: false,
  }
}

it('正式对照只展示发布版，草稿独占的作业与拟移入动作只出现在草稿对照', async () => {
  const active = job('已发布需求', 'A'),
    staged = job('草稿新增需求', 'B')
  const api = { get: vi.fn().mockResolvedValue({ tasks: [active] }), post: vi.fn() }
  const pane = mount(MachineQueueCompare, {
    props: {
      api: api as unknown as PlanningApi,
      published: 'release',
      saved: [active, staged],
      jobs: [active, staged],
      machines: ['A', 'B'].map((id) => ({ id, code: id })),
      active,
      editable: true,
    },
  })
  await flushPromises()
  const labeled = (name: string) =>
    pane
      .findAll('label')
      .find((label) => label.text().startsWith(name))!
      .get('select')
  await labeled('目标机台').setValue('B')
  expect(pane.text()).toContain('草稿新增需求')
  await labeled('队列依据').setValue('released')
  expect(pane.text()).toContain('已发布需求')
  expect(pane.text()).not.toContain('草稿新增需求')
  expect(pane.find('input[type=number]').exists()).toBe(false)
  expect(api.post).not.toHaveBeenCalled()
  pane.unmount()
})

it('不在所选来源队列的作业不能通过对照发出移机操作', async () => {
  const active = job('A1', 'A')
  const pane = mount(MachineQueueCompare, {
    props: {
      api: { get: vi.fn() } as unknown as PlanningApi,
      jobs: [active],
      saved: [active],
      active,
      editable: true,
      machines: ['A', 'B', 'C'].map((id) => ({ id, code: id })),
    },
  })
  const selects = pane.get('.compare-selectors').findAll('select')
  await selects[0]!.setValue('B')
  await selects[1]!.setValue('C')
  expect(pane.get('.compare-placement .action').attributes('disabled')).toBeDefined()
  expect(pane.emitted('place')).toBeUndefined()
  pane.unmount()
})
