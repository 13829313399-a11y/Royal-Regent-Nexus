import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'

const { workspaceMock, monthlyAction, monthlyExport } = vi.hoisted(() => ({ workspaceMock: vi.fn(), monthlyAction: vi.fn(), monthlyExport: vi.fn() }))
vi.mock('@/api/cartonSupplierSettlement', () => ({
  supplierSettlementApi: { monthlyAction, monthlyExport, monthlyWorkspace: workspaceMock, supplierMonthlyWorkspace: workspaceMock },
}))

import Component from '../CartonSettlementOverview.vue'

const line = (overrides: Record<string, unknown> = {}) => ({
  source_key: 'RECEIPT:1', kind: 'RECEIPT', document_no: 'DN-1', acceptance_date: '2026-10-02', date_basis: 'ACCEPTANCE',
  customer_name: 'Dickie', contract_no: 'SC-1', item_no: 'ITEM-1', packaging_type: '外箱', paper_quality: 'A33',
  specification: '30*20*15', unit: '个', quantity: '100', unit_price: '3.20', amount: '320.00', currency: 'CNY', issues: [],
  ...overrides,
})

function settlement(overrides: Record<string, unknown> = {}) {
  return {
    factory_id: 'huaxing', supplier_id: 'SUP', supplier_name: '东康',
    period: new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' }).slice(0, 7), currency: 'CNY',
    source_fingerprint: 'fingerprint', status: 'OPEN', locked_at: null, locked_by: null, locked_totals: null, stale: false,
    submitted_at: null, submitted_by: null, supplier_confirmed_at: null, supplier_confirmed_by: null,
    disputed_reason: '', unlocked_reason: '', can_submit: false, can_lock: false, read_only: true,
    totals: { inbound: '1380.00', returns: '0.00', refunds: '0.00', net: '1380.00', verified_net: '1380.00', pending_price_lines: 0,
      documents: 2, receipt_lines: 3, return_lines: 0, refund_lines: 0 },
    blockers: [], lines: [line({}), line({ source_key: 'RECEIPT:2', document_no: 'DN-1', quantity: '50', amount: '160.00' }),
      line({ source_key: 'RECEIPT:3', document_no: 'DN-2', customer_name: 'BUZZ', packaging_type: '刀卡', quantity: '200', amount: '900.00' })],
    ...overrides,
  }
}

beforeEach(() => { workspaceMock.mockReset() })

it('adds the personal HKD reference only to CNY totals while querying and displaying original amounts', async () => {
  workspaceMock.mockImplementation(async (factory, period, currency) => settlement({ factory_id: factory, period, currency }))
  const reference = vi.fn((value: string) => `港币参考 HK$${(Number(value) * 1.1).toFixed(2)}`)
  const wrapper = mount(Component, { props: { factoryId: 'huaxing', moneyReference: reference } })
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('1,380.00 人民币')
    expect(wrapper.text()).toContain('港币参考 HK$1518.00')
    expect(reference).toHaveBeenCalledWith('1380.00', 'CNY')
    await wrapper.get('[aria-label="本月对账币种"]').setValue('HKD')
    await flushPromises()
    expect(workspaceMock).toHaveBeenLastCalledWith('huaxing', expect.any(String), 'HKD')
    expect(wrapper.text()).toContain('1,380.00 港币')
    expect(wrapper.text()).not.toContain('港币参考 HK$')
  } finally { wrapper.unmount() }
})

it('leaves unpriced totals pending without converting them into a zero HKD figure', async () => {
  workspaceMock.mockResolvedValue(settlement({ totals: { ...settlement().totals, inbound: null, net: null } }))
  const reference = vi.fn(() => '港币参考 HK$0.00')
  const wrapper = mount(Component, { props: { factoryId: 'huaxing', moneyReference: reference } })
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('待核价 人民币')
    expect(reference).toHaveBeenCalledExactlyOnceWith('0.00', 'CNY')
  } finally { wrapper.unmount() }
})

it.each([false, true])('separates the formal amount from supplier evidence for supplier=%s', async supplier => {
  const month = settlement()
  const totals = { ...month.totals, inbound: null, net: null, verified_net: '8.00', pending_price_lines: 3, receipt_lines: 5 }
  const alpha = { ...totals, pending_price_lines: 1, receipt_lines: 2 }
  const beta = { ...totals, verified_net: '0.00', pending_price_lines: 2, receipt_lines: 3 }
  const pending = { customer_key: 'code:ALPHA', customer_name: '甲客户', quantity: '10', amount: null, unit_price: null,
    supplier_original_price: { unit_price: '2', reference_amount: '20.00' } }
  const rows = [
    line({ ...pending, document_no: 'DN-PROPOSED' }),
    line({ source_key: 'RECEIPT:2', customer_key: 'code:ALPHA', document_no: 'DN-PRICED', amount: '8.00' }),
    line({ ...pending, source_key: 'RECEIPT:3', customer_key: 'code:BETA', document_no: 'DN-ZERO',
      supplier_original_price: { unit_price: '0', reference_amount: '0.00' } }),
    line({ ...pending, source_key: 'RECEIPT:4', customer_key: 'code:BETA', document_no: 'DN-BLANK',
      supplier_original_price: { unit_price: null, reference_amount: null } }),
    line({ ...pending, source_key: 'RECEIPT:5', customer_key: 'code:BETA', document_no: 'DN-FREE', amount: '0.00', unit_price: '0' }),
  ]
  workspaceMock.mockResolvedValueOnce(settlement({
    totals, customers: [{ key: 'code:ALPHA', name: '甲客户', totals: alpha }, { key: 'code:BETA', name: '乙客户', totals: beta }], lines: rows,
  }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing', supplier, factories: [{ factory_id: 'huaxing' }] } })
  try {
    await flushPromises()
    const detail = wrapper.get('[aria-label="本月对账明细表"]')
    const findLine = (document: string) => detail.findAll('tbody tr').find(row => row.text().includes(document))!
    expect(findLine('DN-PROPOSED').get('[data-label="结算金额"] span').text()).toBe('待核价')
    expect(findLine('DN-PROPOSED').text()).toContain('供应商原价 2.00')
    expect(findLine('DN-PROPOSED').text()).toContain('原价参考 20.00')
    expect(findLine('DN-ZERO').get('[data-label="结算金额"] span').text()).toBe('待核价')
    expect(findLine('DN-ZERO').text()).toContain('供应商原价 0.00')
    expect(findLine('DN-BLANK').text()).toContain('供应商原价 未提供')
    expect(findLine('DN-BLANK').text()).not.toContain('原价参考')
    expect(findLine('DN-FREE').get('[data-label="结算金额"] span').text()).toBe('0.00')

    const wholeMonth = wrapper.get('[aria-label="本厂东康总额"]')
    expect(wholeMonth.text()).toContain('待核价 人民币')
    expect(wholeMonth.text()).toContain('已核实净额小计 8.00 · 待核价 3 行')
    await wrapper.get('[aria-label="本月对账客户"]').setValue('code:ALPHA')
    const customer = wrapper.get('[aria-label="所选客户小计"]')
    expect(customer.text()).toContain('应结 待核价')
    expect(customer.text()).toContain('已核实净额小计 8.00 · 待核价 1 行')
    expect(wholeMonth.text()).toContain('待核价 3 行')

    workspaceMock.mockResolvedValueOnce(settlement({
      totals: { ...totals, verified_net: '38.00', pending_price_lines: 2 },
      customers: [{ key: 'code:ALPHA', name: '甲客户', totals: { ...alpha, inbound: '38.00', net: '38.00', pending_price_lines: 0 } }],
      lines: [{ ...rows[0], amount: '30.00', unit_price: '3' }, ...rows.slice(1)],
    }))
    await wrapper.findAll('button').find(button => button.text() === '刷新')!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[aria-label="所选客户小计"]').text()).toContain('应结 38.00')
    const confirmed = wrapper.get('[aria-label="本月对账明细表"] tbody tr')
    expect(confirmed.get('[data-label="结算金额"] span').text()).toBe('30.00')
    expect(confirmed.text()).toContain('原价参考 20.00')
  } finally { wrapper.unmount() }
})

function deferred<T>() {
  let resolve!: (value: T) => void, reject!: (reason: Error) => void
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

it.each(['factory', 'period', 'currency'] as const)('automatically reloads %s and immediately hides previous amounts', async field => {
  workspaceMock.mockImplementationOnce(async (factory, period, currency) => settlement({ factory_id: factory, period, currency }))
  const pending = deferred<ReturnType<typeof settlement>>()
  workspaceMock.mockReturnValueOnce(pending.promise)
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('1,380.00')
    const query = { factory: 'huaxing', period: wrapper.get<HTMLInputElement>('[aria-label="本月对账月份"]').element.value, currency: 'CNY' }
    if (field === 'factory') { query.factory = 'huakang-a'; await wrapper.setProps({ factoryId: query.factory }) }
    if (field === 'period') { query.period = '2025-12'; await wrapper.get('[aria-label="本月对账月份"]').setValue(query.period) }
    if (field === 'currency') { query.currency = 'USD'; await wrapper.get('[aria-label="本月对账币种"]').setValue(query.currency) }
    expect(workspaceMock).toHaveBeenLastCalledWith(query.factory, query.period, query.currency)
    expect(wrapper.text()).not.toContain('1,380.00')
    expect(wrapper.find('[aria-label="本月对账明细表"]').exists()).toBe(false)
    expect(wrapper.get('[role="status"]').text()).toContain('正在汇总')
    pending.resolve(settlement({ factory_id: query.factory, period: query.period, currency: query.currency,
      totals: { ...settlement().totals, inbound: '42.00', net: '42.00' } }))
    await flushPromises()
    expect(wrapper.text()).toContain('42.00')
    expect(wrapper.find('[role="status"]').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('ignores old successes and failures after a factory round trip', async () => {
  const first = deferred<ReturnType<typeof settlement>>(), second = deferred<ReturnType<typeof settlement>>()
  workspaceMock.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    .mockImplementationOnce(async (factory, period, currency) => settlement({ factory_id: factory, period, currency }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await wrapper.setProps({ factoryId: 'huakang-a' })
    await wrapper.setProps({ factoryId: 'huaxing' }); await flushPromises()
    expect(wrapper.text()).toContain('1,380.00')
    second.resolve(settlement({ factory_id: 'huakang-a', supplier_name: 'OLD-FACTORY-DATA' }))
    first.reject(new Error('OLD-FACTORY-ERROR')); await flushPromises()
    expect(wrapper.text()).not.toContain('OLD-FACTORY')
    expect(wrapper.text()).toContain('1,380.00')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('keeps only the latest month and currency result when responses arrive out of order', async () => {
  const old = deferred<ReturnType<typeof settlement>>()
  workspaceMock.mockReturnValueOnce(old.promise)
    .mockImplementation(async (factory, period, currency) => settlement({ factory_id: factory, period, currency,
      lines: [line({ amount: '25.00' })], totals: { ...settlement().totals, inbound: '25.00', net: '25.00' } }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await wrapper.get('[aria-label="本月对账月份"]').setValue('2025-12')
    await wrapper.get('[aria-label="本月对账币种"]').setValue('USD'); await flushPromises()
    old.resolve(settlement({ supplier_name: 'OLD-MONTH' })); await flushPromises()
    expect(wrapper.text()).toContain('25.00 美元')
    expect(wrapper.text()).not.toContain('1,380.00')
    expect(wrapper.text()).not.toContain('OLD-MONTH')
  } finally { wrapper.unmount() }
})

it('clears old figures when the current read fails and permits a read-only retry', async () => {
  workspaceMock.mockImplementationOnce(async (factory, period, currency) => settlement({ factory_id: factory, period, currency }))
    .mockRejectedValueOnce(new Error('月结读取失败'))
    .mockImplementationOnce(async (factory, period, currency) => settlement({ factory_id: factory, period, currency }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    await wrapper.get('[aria-label="本月对账币种"]').setValue('USD'); await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('月结读取失败')
    expect(wrapper.text()).not.toContain('1,380.00')
    expect(wrapper.text()).not.toContain('本月没有已验收送货或退货')
    await wrapper.findAll('button').find(button => button.text() === '刷新')!.trigger('click'); await flushPromises()
    expect(wrapper.text()).toContain('1,380.00 美元')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('does not request an empty month or retain its previous amount', async () => {
  workspaceMock.mockImplementation(async (factory, period, currency) => settlement({ factory_id: factory, period, currency }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    await wrapper.get('[aria-label="本月对账月份"]').setValue('')
    expect(workspaceMock).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).not.toContain('1,380.00')
    expect(wrapper.get('[role="alert"]').text()).toContain('有效的对账月份')
    await wrapper.get('[aria-label="本月对账月份"]').setValue('2025-12'); await flushPromises()
    expect(workspaceMock).toHaveBeenLastCalledWith('huaxing', '2025-12', 'CNY')
  } finally { wrapper.unmount() }
})

it('reloads the same factory for a different viewer and rejects inconsistent response scopes', async () => {
  workspaceMock.mockImplementationOnce(async (factory, period, currency) => settlement({ factory_id: factory, period, currency }))
    .mockResolvedValueOnce(settlement({ factory_id: 'huakang-a' }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing', viewerKey: 'viewer-a' } })
  try {
    await flushPromises()
    await wrapper.setProps({ viewerKey: 'viewer-b' }); await flushPromises()
    expect(workspaceMock).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).not.toContain('1,380.00')
    expect(wrapper.get('[role="alert"]').text()).toContain('不一致')
  } finally { wrapper.unmount() }
})

it('offers Excel to a read-only account and keeps writing actions hidden', async () => {
  workspaceMock.mockResolvedValue(settlement({ can_export: true, confirmed_versions: [1] }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  await new Promise(resolve => setTimeout(resolve, 0)); await wrapper.vm.$nextTick()
  expect(workspaceMock).toHaveBeenCalledWith('huaxing', expect.any(String), 'CNY')
  const text = wrapper.text()
  expect(text).toContain('本月已验收送货')
  expect(text).toContain('1,380.00')
  expect(text).toContain('人民币')
  expect(text).toContain('只读')
  expect(text).toContain('已确认原版保留签认时的金额和逐行依据')
  const labels = wrapper.findAll('button').map(button => button.text())
  expect(labels).toContain('刷新')
  expect(labels).toContain('导出实时账本 Excel')
  expect(labels).toContain('导出已确认原版 Excel')
  await wrapper.setProps({ search: 'DN-2' })
  expect(wrapper.findAll('button').map(b => b.text())).toContain('导出筛选明细 Excel')
  expect(labels).not.toContain('提交全月对账')
  expect(labels).not.toContain('核价 / 改价')
  expect(labels).not.toContain('提交供应商核对')
  expect(labels).not.toContain('完成月结并锁定')
  expect(labels).not.toContain('解锁重核')
  expect(wrapper.get('[aria-label="本月对账币种"]').findAll('option').map(option => option.text())).toEqual(['人民币', '港币', '美元'])
  wrapper.unmount()
})

it('lists blocking items as reference only, without submission controls', async () => {
  workspaceMock.mockResolvedValue(settlement({ blockers: ['1 行送货单价待核实：DN-9 ITEM-9'] }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  await new Promise(resolve => setTimeout(resolve, 0)); await wrapper.vm.$nextTick()
  expect(wrapper.text()).toContain('1 行送货单价待核实')
  expect(wrapper.text()).toContain('按单号打开原凭证核对')
  expect(wrapper.findAll('button').map(button => button.text())).not.toContain('提交供应商核对')
  wrapper.unmount()
})

it('refreshes the read-only view without calling any write endpoint', async () => {
  workspaceMock.mockResolvedValue(settlement())
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  await new Promise(resolve => setTimeout(resolve, 0)); await wrapper.vm.$nextTick()
  await wrapper.findAll('button').find(button => button.text() === '刷新')!.trigger('click')
  await new Promise(resolve => setTimeout(resolve, 0)); await wrapper.vm.$nextTick()
  expect(workspaceMock).toHaveBeenCalledTimes(2)
  expect(wrapper.text()).toContain('本月应结')
  wrapper.unmount()
})

it('keeps full-month signing separate from filtered Excel, read-only mode and a retry', async () => {
  workspaceMock.mockResolvedValue(settlement({ read_only: false, can_submit: true, can_export: true, version: 1 }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing', search: 'DN-2' } })
  const button = (label: string) => wrapper.findAll('button').find(b => b.text() === label)!
  try {
    await flushPromises()
    expect(button('提交全月对账').attributes('disabled')).toBeDefined()
    monthlyExport.mockRejectedValueOnce(new Error('download'))
    await button('导出筛选明细 Excel').trigger('click'); await flushPromises()
    expect(monthlyExport).toHaveBeenCalledWith(false, expect.objectContaining({ scope: 'FILTERED', search: 'DN-2' }))
    const priorPeriod = (wrapper.get('[aria-label="本月对账月份"]').element as HTMLInputElement).value
    await button('清空客户/搜索').trigger('click')
    expect(wrapper.emitted('update:search')?.at(-1)).toEqual([''])
    expect((wrapper.get('[aria-label="本月对账月份"]').element as HTMLInputElement).value).toBe(priorPeriod)
    expect(workspaceMock).toHaveBeenCalledTimes(1)
    await wrapper.setProps({ search: '', readOnly: true })
    expect(button('提交全月对账').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ readOnly: false })
    monthlyAction.mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce({})
    await button('提交全月对账').trigger('click'); await flushPromises()
    await button('提交全月对账').trigger('click'); await flushPromises()
    expect(monthlyAction.mock.calls[0]).toEqual(monthlyAction.mock.calls[1])
    expect(monthlyAction).toHaveBeenCalledWith('submit', expect.objectContaining({ expected_version: 1, request_id: expect.any(String) }))
  } finally { wrapper.unmount() }
})

it('filters details and differences by customer and opens the exact receipt with the factory total still visible', async () => {
  const month = settlement()
  const dickie = { ...month.totals, inbound: '480.00', net: '480.00', documents: 1, receipt_lines: 2 }
  const buzz = { ...month.totals, inbound: '900.00', net: '900.00', documents: 1, receipt_lines: 1 }
  workspaceMock.mockResolvedValue(settlement({
    customers: [{ key: 'code:DICKIE', name: 'Dickie', totals: dickie }, { key: 'code:BUZZ', name: 'BUZZ', totals: buzz }],
    lines: [
      line({ customer_key: 'code:DICKIE', issues: ['验收资料待核对'], reference: { kind: 'RECEIPT', id: 'receipt-1' } }),
      line({ source_key: 'RECEIPT:2', customer_key: 'code:BUZZ', customer_name: 'BUZZ', document_no: 'DN-2', issues: ['另一客户的差异'] }),
    ],
  }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    await wrapper.get('[aria-label="本月对账客户"]').setValue('code:DICKIE')
    expect(wrapper.get('[aria-label="本厂东康总额"]').text()).toContain('1,380.00')
    expect(wrapper.get('[aria-label="所选客户小计"]').text()).toContain('480.00')
    const issues = wrapper.get('[aria-label="本月对账待处理清单"]')
    expect(issues.text()).toContain('DN-1')
    expect(issues.text()).not.toContain('另一客户的差异')
    expect(wrapper.get('[aria-label="本月对账明细表"]').text()).not.toContain('DN-2')
    await issues.get('button').trigger('click')
    const open = wrapper.emitted('open-receipt')?.[0]
    expect(open?.slice(0, 2)).toEqual(['huaxing', 'receipt-1'])
    const signal = open?.[2] as AbortSignal
    expect(signal.aborted).toBe(false)
    await wrapper.get('[aria-label="本月对账客户"]').setValue('code:BUZZ')
    expect(signal.aborted).toBe(true)
    expect(workspaceMock).toHaveBeenCalledOnce()
  } finally { wrapper.unmount() }
})


it('opens 3B on the exact pending receipt line and refreshes the ledger after a change', async () => {
  const row = line({ source_key: 'RECEIPT:line-492', unit_price: null, amount: null })
  workspaceMock.mockResolvedValueOnce(settlement({ read_only: true, can_review_prices: true, lines: [row] })).mockResolvedValueOnce(settlement())
  const wrapper = mount(Component, { props: { factoryId: 'huaxing', refreshKey: 0 } })
  try {
    await flushPromises()
    const action = wrapper.get('[aria-label="本月对账待处理清单"]').findAll('button').find(b => b.text() === '核价 / 改价')!
    expect(wrapper.text()).toContain('当前账号可核对价格')
    expect(wrapper.findAll('button').some(b => b.text() === '提交全月对账')).toBe(false)
    await action.trigger('click')
    expect(wrapper.emitted('open-price')).toEqual([['line-492']])
    await wrapper.setProps({ refreshKey: 1 }); await flushPromises()
    expect(workspaceMock).toHaveBeenCalledTimes(2)
    expect(wrapper.get('[aria-label="本月对账待处理清单"]').text()).not.toContain('核价 / 改价')
  } finally { wrapper.unmount() }
})
