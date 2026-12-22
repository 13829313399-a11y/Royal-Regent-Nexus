import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import ScheduleReset from '../ScheduleReset.vue'
import type { Board } from '../model'

const board = { actor: 'planner', factory: 'huaxing', version: 7, machines: [{ id: '1' }] } as Board
const reset = { bills: 2, lines: 3, shots: 1045, blocked: '', backups: [] }
const props = { board, reset, pending: false, busy: false, stale: false }

it('按本厂整批预览，无需手输，取消不提交', async () => {
  const view = mount(ScheduleReset, { props })
  expect(view.text()).toContain('1,045')
  expect(view.text()).toContain('不受当前筛选或勾选限制')
  expect(view.find('input').exists()).toBe(false)
  await view.get('button.plain').trigger('click')
  expect(view.emitted('close')).toHaveLength(1)
  expect(view.emitted('submit')).toBeUndefined()
})

it('点击备份并清空时提交当前厂区和操作人', async () => {
  const view = mount(ScheduleReset, {
    props: { ...props, board: { ...board, factory: 'huadeng' } },
  })
  const button = view.get('button.primary')
  expect(button.text()).toBe('备份并清空')
  expect(view.emitted('submit')).toBeUndefined()
  await button.trigger('click')
  expect(view.emitted('submit')).toEqual([
    ['schedule-clear', { actor: 'planner', confirm: '清空华登排期' }],
  ])
})

it('未确认班产、后端保护、版本过时和提交中均不能清空', async () => {
  const view = mount(ScheduleReset, { props })
  await view.setProps({ busy: true })
  expect(view.get('button.primary').attributes('disabled')).toBeDefined()
  await view.get('button.primary').trigger('click')
  await view.setProps({ busy: false, pending: true })
  expect(view.text()).toContain('未确认')
  expect(view.find('button.primary').exists()).toBe(false)
  await view.setProps({ pending: false, reset: { ...reset, blocked: '已发布' } })
  expect(view.text()).toContain('已发布')
  expect(view.find('button.primary').exists()).toBe(false)
  await view.setProps({ stale: true, reset })
  expect(view.find('button.primary').exists()).toBe(false)
  const refresh = view.findAll('button').find((button) => button.text() === '刷新排期')
  await refresh?.trigger('click')
  expect(view.emitted('refresh')).toHaveLength(1)
  await view.setProps({ stale: false })
  expect(view.emitted('submit')).toBeUndefined()
})

it('空排期没有备份时不能恢复', () => {
  const view = mount(ScheduleReset, {
    props: { ...props, reset: { ...reset, lines: 0, bills: 0, shots: 0 } },
  })
  expect(view.text()).toContain('暂无可恢复的备份')
  expect(view.find('button.primary').exists()).toBe(false)
})

it('本地已发布测试批次核对实际发布版和上模数，点击才撤下，不误用草稿版本', async () => {
  const trial = { release: 5, mounted: 2, running: 1 }
  const view = mount(ScheduleReset, { props: { ...props, reset: { ...reset, trial } } })
  expect(view.text()).toContain('将撤下现场第 5 版，重置 2 台机的上模状态')
  expect(view.text()).toContain('1 条在制明细的班产会一并备份')
  expect(view.find('input').exists()).toBe(false)
  expect(view.emitted('submit')).toBeUndefined()
  await view.get('button.primary').trigger('click')
  expect(view.emitted('submit')).toEqual([
    ['schedule-clear', { actor: 'planner', confirm: '清空华兴排期', withdrawRelease: 5 }],
  ])
  await view.setProps({ reset: { ...reset, trial: { ...trial, mounted: 0 }, blocked: '已锁定' } })
  expect(view.text()).not.toContain('重置 0 台')
  expect(view.find('button.primary').exists()).toBe(false)
})

it('切换备份只更新预览，点击恢复时无需手输，仅提交所选备份的编号', async () => {
  const backups = ['new', 'old'].map((id, i) => ({
    id,
    version: 6 - i,
    stamp: '2026-12-20T08:00:00',
    actor: '排期员',
    source: '试跑',
    bills: 1,
    lines: i + 4,
    shots: i + 10,
    ...(i === 0 && { trial: { release: 4, mounted: 2, running: 0 } }),
  }))
  const view = mount(ScheduleReset, { props: { ...props, reset: { ...reset, backups } } })
  expect(view.find('select').exists()).toBe(false)
  await view.setProps({ reset: { ...reset, lines: 0, bills: 0, shots: 0, backups } })
  expect(view.find('input').exists()).toBe(false)
  expect(view.get('dl').text()).toContain('10')
  expect(view.text()).toContain('原现场第 4 版，当时有 2 台机已上模')
  expect(view.text()).toContain('仅恢复到草稿，需重新发布、上模')
  await view.get('select').setValue('old')
  expect(view.get('dl').text()).toContain('11')
  expect(view.text()).not.toContain('本地测试')
  expect(view.emitted('submit')).toBeUndefined()
  expect(view.get('button.primary').text()).toBe('恢复排期')
  await view.get('button.primary').trigger('click')
  expect(view.emitted('submit')).toEqual([
    ['schedule-restore', { actor: 'planner', confirm: '恢复华兴排期', backupId: 'old' }],
  ])
})
