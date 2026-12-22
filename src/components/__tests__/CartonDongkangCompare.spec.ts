import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { compareDongkang, type Comparison } from '@/api/cartonDongkang'
import type { MonthlyReconciliation, MonthlySettlementLine } from '@/api/cartonSupplierSettlement'
import Component from '../CartonDongkangCompare.vue'

vi.mock('@/api/cartonDongkang', () => ({ compareDongkang: vi.fn() }))
const compare = vi.mocked(compareDongkang)
enableAutoUnmount(afterEach)
beforeEach(() => { compare.mockReset() })

const scope = { factory_id: 'huaxing', period: '2026-10', currency: 'CNY', source_fingerprint: 'v1' }
const date = '2026-10-22'
function receipt(key: string, id: string, number: string, amount: string): MonthlySettlementLine {
  return {
    source_key: key, kind: 'RECEIPT', reference: { kind: 'RECEIPT', id }, document_no: number,
    acceptance_date: date, date_basis: 'ACCEPTANCE', quantity: '1', unit_price: amount, amount,
    currency: 'CNY', issues: [],
  }
}
const ledger: MonthlyReconciliation = {
  ...scope, supplier_name: '东康',
  totals: { inbound: '140.00', net: '140.00', verified_net: '140.00', returns: '0', refunds: '0',
    pending_price_lines: 0, documents: 2, receipt_lines: 3, return_lines: 0, refund_lines: 0 },
  lines: [receipt('a', 'R1', '001-A', '50.00'), receipt('b', 'R2', '002-B', '40.00'),
    receipt('c', 'R2', '002-B', '50.00')],
}
const result: Comparison = {
  ...scope, gross: '150.00', inbound: '140.00', difference: '10.00', deducted: '15.00', net: '135.00',
  files: [
    { filename: '上旬.xls', sheet: '对账', count: 1, gross: '50.00', net: '50.00', deductions: [] },
    { filename: '下旬.xlsx', sheet: '对账', count: 1, gross: '100.00', net: '85.00',
      deductions: [{ row: 9, label: '运费', amount: '15.00' }] },
  ],
  rows: [
    { number: '001-A', status: 'MATCH', sources: ['a'], accepted: [date], issues: [],
      bill: { file: 0, row: 6, amount: '50.00', date: '2026-10-09', weight: null }, amount: '50.00', difference: '0.00' },
    { number: '002-B', status: 'DIFFERENT', sources: ['b', 'c'], accepted: [date], issues: [],
      bill: { file: 1, row: 8, amount: '100.00', date, weight: '12' }, amount: '90.00', difference: '10.00' },
  ],
}

function setup() {
  const wrapper = mount(Component, { props: { ledger, disabled: false, factoryName: '华兴' } })
  const picker = wrapper.get<HTMLInputElement>('input[type=file]')
  const files = result.files.map(file => new File([file.filename], file.filename))
  Object.defineProperty(picker.element, 'files', { value: files })
  const button = (label: string) => wrapper.findAll('button').find(b => b.text() === label)!
  return { wrapper, files, button, select: () => picker.trigger('change') }
}

it('一次核对同月分单，扣费独列，默认只看差异并按原收料单去重追查', async () => {
  compare.mockResolvedValue(result)
  const { wrapper, files, button, select } = setup()
  expect(wrapper.get('input[type=file]').attributes('multiple')).toBeDefined()
  await select()
  await flushPromises()
  expect(compare).toHaveBeenCalledTimes(1)
  expect(compare).toHaveBeenCalledWith('huaxing', '2026-10', 'CNY', files, expect.any(AbortSignal))
  expect(wrapper.text()).toContain('运费 15.00 元')
  expect(wrapper.text()).toContain('东康表列净额 135.00 元')
  expect(wrapper.text()).toContain('东康减验收（元）+10.00')
  expect(button('待核对 1').attributes('aria-pressed')).toBe('true')
  const body = wrapper.get('tbody')
  expect(body.text()).not.toContain('001-A')
  expect(body.text()).toContain('002-B')
  expect(body.text()).toContain('第 2 份 · 第 8 行')
  expect(body.text()).toContain('金额不符')
  expect(body.text()).toContain('+10.00')
  expect(body.findAll('button')).toHaveLength(1)
  await button('原收料单').trigger('click')
  expect(wrapper.emitted('receipt')).toEqual([[expect.objectContaining({
    document_no: '002-B', reference: { kind: 'RECEIPT', id: 'R2' },
  }), expect.any(Event)]])
  await button('全部 2').trigger('click')
  expect(body.text()).toContain('001-A')
  await wrapper.get('input[type=search]').setValue(' 001-a ')
  expect(body.text()).toContain('金额一致')
  expect(body.text()).not.toContain('002-B')
})

it('缺价时验收合计和差额显示待核价，保留原单核查入口', async () => {
  compare.mockResolvedValue({
    ...result, inbound: null, difference: null,
    rows: [result.rows[0]!, { ...result.rows[1]!, status: 'UNPRICED', amount: null, difference: null }],
  })
  const { wrapper, select } = setup()
  await wrapper.setProps({ ledger: {
    ...ledger, totals: { ...ledger.totals, inbound: null, net: null, pending_price_lines: 1 },
    lines: ledger.lines.map(line => line.source_key === 'b' ? { ...line, unit_price: null, amount: null } : line),
  } })
  await select()
  await flushPromises()
  expect(wrapper.text()).toContain('本月验收货款待核价')
  expect(wrapper.text()).toContain('东康减验收（元）待核价')
  expect(wrapper.get('tbody').text()).toContain('待核价')
  expect(wrapper.get('tbody button').text()).toContain('原收料单')
})

it('重新核对先通知父页刷新，清空旧差异，收到新账后沿用原文件', async () => {
  compare.mockResolvedValueOnce(result).mockResolvedValueOnce({ ...result, source_fingerprint: 'v2' })
  const { wrapper, files, button, select } = setup()
  await select()
  await flushPromises()
  await button('重新核对').trigger('click')
  expect(wrapper.emitted('reload')).toHaveLength(1)
  await wrapper.setProps({ ledger: null, disabled: true })
  expect(wrapper.find('table').exists()).toBe(false)
  expect(button('重新核对').element.disabled).toBe(true)
  expect(compare).toHaveBeenCalledTimes(1)
  await wrapper.setProps({ ledger: { ...ledger, source_fingerprint: 'v2' }, disabled: false })
  await flushPromises()
  expect(compare).toHaveBeenCalledTimes(2)
  expect(compare.mock.calls[1]![3][0]).toBe(files[0])
  expect(compare.mock.calls[1]![3][1]).toBe(files[1])
  expect(wrapper.get('tbody').text()).toContain('002-B')
})

it.each([{ factory_id: 'huadeng' }, { period: '2026-09' }, { currency: 'HKD' }, { source_fingerprint: 'old' }])(
  '拒绝与当前月账不一致的响应 %j', async mismatch => {
    compare.mockResolvedValue({ ...result, ...mismatch })
    const { wrapper, select } = setup()
    await select()
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('重新核对')
    expect(wrapper.find('table').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('下旬.xlsx')
  },
)

it('核对中清除文件会取消请求，即使旧结果迟到也不恢复明细', async () => {
  let finish!: (value: Comparison) => void
  compare.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  const { wrapper, select, button } = setup()
  await select()
  expect(wrapper.get('[role=status]').text()).toContain('2 份账单')
  expect(button('重新核对').element.disabled).toBe(true)
  await button('清除文件').trigger('click')
  expect(compare.mock.calls[0]![4].aborted).toBe(true)
  finish(result)
  await flushPromises()
  expect(wrapper.find('table').exists()).toBe(false)
  expect(wrapper.find('[role=status]').exists()).toBe(false)
  expect(button('选择东康 Excel').element.disabled).toBe(false)
})
