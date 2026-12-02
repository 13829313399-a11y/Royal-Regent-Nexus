import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { planningApi, type PlanningApi } from '@/api/injectionPlanning'
import { http } from '@/lib/http'
import LocalPlanDesk from '../LocalPlanDesk.vue'
import ResourceTimeline from '../ResourceTimeline.vue'
import type { Period, Timeline, Work } from '../assistTypes'

const at = '2026-11-27T08:00:00+08:00'
const end = '2026-11-28T08:00:00+08:00'
const job = {
  demand_id: 'job',
  code: '合成件',
  machine_id: 'A',
  sequence: 1,
  mold_id: 'M',
  due: '2026-11-27',
} as Work
const bar = {
  demand_id: 'job',
  lane: 'A',
  machine_id: 'A',
  mold_id: 'M',
  start: at,
  end,
  layer: 'plan',
  kind: 'production',
  order_no: '合成件',
  due: job.due,
  protected: null,
} as Period
const base = {
  start: at,
  end,
  as_of: at,
  plan: { id: 'draft' },
  revision: 1,
  axis: 'machine',
  machines: ['A', 'B', 'C'].map((id) => ({ id, code: id })),
  resources: [{ id: 'A', code: '机 A' }],
  unknown: [],
  tasks: [job],
  bars: [bar],
  occupancy: [],
  calendar: [],
  shifts: [],
} as unknown as Timeline

describe('P3 草稿和现场证据', () => {
  it('万单冷读使用独立时限，并保留显式厂区和离开页面的取消信号', async () => {
    const post = vi.spyOn(http, 'post').mockResolvedValue({ data: {} })
    try {
      const signal = new AbortController().signal
      const api = planningApi('huaxing', signal)
      await api.post('/assist/window', {})
      expect(post.mock.calls[0]?.[2]).toMatchObject({
        signal,
        params: { factory_id: 'huaxing' },
        timeout: 60_000,
      })
      await api.post('/daily/query', {})
      expect(post.mock.calls[1]?.[2]).not.toHaveProperty('timeout')
    } finally {
      post.mockRestore()
    }
  })
  it('正式图层保留原签无交期，键盘 M 只从可调整预测区进入', async () => {
    const signed = { ...bar, layer: 'published', due: null }
    const view = mount(ResourceTimeline, {
      props: {
        data: { ...base, bars: [bar, signed] },
        editable: true,
        selected: 'job',
        selectedPeriod: signed,
      },
    })
    expect(view.find('.p3-due-mark').exists()).toBe(false)
    await view.get('button.published').trigger('keydown', { key: 'm' })
    expect(view.emitted('move')).toBeUndefined()
    await view.get('button.plan').trigger('keydown', { key: 'm' })
    expect(view.emitted('move')).toEqual([['job', 'A', null]])
    view.unmount()
  })
  it('改目标会移除旧机参照，过期凭据只能重新核对', async () => {
    const post = vi.fn(async (path: string) => {
      if (path === '/assist/queue') return { data: [], total: 0 }
      if (path === '/assist/preview')
        return {
          basis: { factory_revision: 1 },
          token: 'signed',
          applicable: true,
          changed: 1,
          blockers: [],
          differences: [],
          fault: [],
        }
      if (path === '/assist/apply')
        throw { isAxiosError: true, response: { status: 409, data: { detail: '已更新' } } }
      throw Error(path)
    })
    const view = mount(LocalPlanDesk, {
      props: {
        api: { post } as unknown as PlanningApi,
        data: base,
        active: job,
        target: 'B',
        before: 'old-anchor',
      },
    })
    const label = (text: string) => view.findAll('label').find((l) => l.text().startsWith(text))!
    const button = (text: string) => view.findAll('button').find((b) => b.text().startsWith(text))!
    await label('目标机台').get('select').setValue('C')
    await button('预览变更').trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      '/assist/preview',
      expect.objectContaining({ moves: [expect.objectContaining({ machine_id: 'C', before_id: null })] }),
    )
    await label('调整依据').get('input').setValue('合成试验')
    await label('已核对').get('input').setValue(true)
    await button('接受方案').trigger('click')
    await flushPromises()
    expect(view.text()).toContain('重新预览')
    expect(button('接受方案')).toBeUndefined()
    view.unmount()
  })
})
