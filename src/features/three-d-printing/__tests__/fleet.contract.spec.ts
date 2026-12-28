import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import type { ThreeDPrinter, ThreeDSchedule } from '@/types/threeDPrinting'
import FleetOverview from '../components/FleetOverview.vue'
import LegacyPrinterGrid from '../components/LegacyPrinterGrid.vue'
import { workspaceKey } from '../context'
import { effectiveState, hasLayers, hasProgress, hasRemaining, observationTime, printerStateText } from '../printerPresentation'
import { adviceFor, type MachineAdvice } from '../scheduleAdvice'

function printer(no: number, overrides: Partial<ThreeDPrinter> = {}): ThreeDPrinter {
  return {
    id: 'p' + no, machine_no: no, enabled: true, connected: true, factory_id: 'huakang-a',
    name: no + '号机', printer_type: 'bambu', model: 'P1S', state: 'RUNNING',
    current_file: 'gear-' + no + '.3mf', progress_percent: 43, remaining_minutes: 15,
    layer_num: 3, total_layers: 25, live_material: 'PLA', nozzle_temperature: 215, bed_temperature: 60,
    last_seen_at: new Date().toISOString(), status_stale: false, error_text: '', ...overrides,
  }
}

function context(printers: ThreeDPrinter[]) {
  const dashboard = ref({ printers })
  const openPrinter = vi.fn()
  const value = {
    dashboard, selectedPrinter: ref(''), openPrinter, activeTab: ref('overview'),
    live: { connected: ref(true) }, updateError: ref(''), stateLabel: printerStateText,
  }
  return { global: { provide: { [workspaceKey as symbol]: value } }, dashboard, openPrinter }
}

afterEach(() => vi.useRealTimers())

describe('华康 A 机群显示', () => {
  it('按机号稳定排列，筛选时只保留需要关注的设备，源数据顺序不变', async () => {
    const rows = [printer(11, { state: 'ERROR' }), printer(1), printer(3, { state: 'PAUSE' })]
    const { global, dashboard } = context(rows)
    const wrapper = mount(LegacyPrinterGrid, { global })
    const ids = () => wrapper.findAll('.legacy-machine').map(b => b.attributes('data-printer'))
    expect(ids()).toEqual(['p1', 'p3', 'p11'])
    expect(rows.map(p => p.machine_no)).toEqual([11, 1, 3])
    await wrapper.get('.monitor-metrics button').trigger('click')
    expect(ids()).toEqual(['p3', 'p11'])
    dashboard.value = { printers: [printer(3), printer(1), printer(11, { state: 'ERROR' })] }
    await nextTick()
    expect(ids()).toEqual(['p11'])
    wrapper.unmount()
  })

  it('速查不要求展开机群，点击直接打开对应机台', async () => {
    const { global, openPrinter } = context([printer(4), printer(1)])
    const wrapper = mount(LegacyPrinterGrid, { global, props: { summary: true } })
    expect(wrapper.get('.toggle-monitor').attributes('aria-expanded')).toBe('false')
    await wrapper.get('.quick-machines [data-printer="p4"]').trigger('click')
    expect(openPrinter).toHaveBeenCalledWith('p4')
    await wrapper.get('.toggle-monitor').trigger('click')
    expect(wrapper.find('.quick-machines').exists()).toBe(false)
    expect(wrapper.get('.toggle-monitor').attributes('aria-expanded')).toBe('true')
    wrapper.unmount()
  })

  it('切换机台时独立显示上报的进度、余时和层数，保留零，部分缺失不推算', async () => {
    const { global, dashboard } = context([
      printer(2, { progress_percent: NaN, layer_num: undefined, remaining_minutes: 0 }),
      printer(1, { progress_percent: 0, layer_num: 0, remaining_minutes: NaN }),
    ])
    const wrapper = mount(FleetOverview, { global })
    const bay = () => wrapper.get('.focus-bay')
    expect(bay().get('[role="progressbar"]').attributes('aria-valuenow')).toBe('0')
    expect(bay().text()).toContain('0 / 25 层')
    expect(bay().text()).toContain('余时待上报')
    await wrapper.findAll('.fleet-map button')[1]!.trigger('click')
    expect(bay().text()).toContain('gear-2.3mf')
    expect(bay().text()).toContain('剩余 0 分钟')
    expect(bay().text()).toContain('进度待上报')
    expect(bay().text()).toContain('暂无有效层数')
    expect(bay().find('[role="progressbar"]').exists()).toBe(false)
    dashboard.value = { printers: [printer(1), printer(2, { progress_percent: 7, layer_num: 18 })] }
    await nextTick()
    expect(bay().text()).toContain('gear-2.3mf')
    expect(bay().text()).toContain('18 / 25 层')
    expect(bay().get('[role="progressbar"]').attributes('aria-valuenow')).toBe('7')
    wrapper.unmount()
  })

  it('断流后按单机上报时间自动过期，收到新上报后恢复，离线不推断完工', async () => {
    vi.useFakeTimers()
    const first = printer(1, { last_seen_at: new Date(Date.now() - 29_000).toISOString() })
    const { global, dashboard } = context([first])
    const wrapper = mount(FleetOverview, { global })
    const bay = () => wrapper.get('.focus-bay')
    expect(bay().text()).toContain('43%')
    await vi.advanceTimersByTimeAsync(1001)
    expect(bay().text()).toContain('等待状态更新')
    expect(bay().text()).not.toContain('43%')
    expect(bay().text()).toContain('暂无有效层数')
    expect(first.connected).toBe(true)
    dashboard.value = { printers: [printer(1, { progress_percent: 61 })] }
    await nextTick()
    expect(bay().text()).toContain('61%')
    dashboard.value = { printers: [printer(1, { state: 'FINISH', status_stale: true, connected: false })] }
    await nextTick()
    expect(bay().text()).toContain('设备离线')
    expect(bay().text()).not.toContain('打印已完成')
    wrapper.unmount()
    expect(vi.getTimerCount()).toBe(0)
  })

  it('拒绝异常数值，历史无时区时间按车间时区解读', () => {
    expect(observationTime('2026-12-01 08:00:00')).toBe(Date.parse('2026-12-01T00:00:00Z'))
    expect([null, -1, Infinity, NaN, 101, '70'].some(hasProgress)).toBe(false)
    expect(hasRemaining(0)).toBe(true)
    expect(hasRemaining(null)).toBe(false)
    expect(hasLayers(printer(1, { layer_num: 26 }))).toBe(false)
    expect(hasLayers(printer(1, { layer_num: 3.5 }))).toBe(false)
    expect(effectiveState(printer(1, { status_stale: true }))).toBe('STALE')
  })
})

it('只为相同 ID、相同版本且待排的计划展示推荐机台', () => {
  const plan: ThreeDSchedule = {
    id: 's', factory_id: 'huakang-a', legacy_id: '', business_date: '2026-12-03',
    product_id: 'p', product_name: '齿轮', customer: '', material_name: 'PLA',
    weight_g: 5, quantity: 1, machine_no: 0, priority: 'normal', status: 'pending',
    remark: '', revision: 4, created_at: '', updated_at: '',
  }
  const item: MachineAdvice = {
    schedule: plan, schedule_id: 's', machine_no: 3, assigned: false,
    product_name: plan.product_name, quantity: 1, due_date: plan.business_date, reason: '材料适配',
  }
  const map = new Map([['s', item]])
  expect(adviceFor(plan, map)).toEqual(item)
  expect(adviceFor({ ...plan, revision: 5 }, map)).toBeUndefined()
  expect(adviceFor({ ...plan, status: 'done' }, map)).toBeUndefined()
  expect(adviceFor({ ...plan, id: 'x' }, map)).toBeUndefined()
})
