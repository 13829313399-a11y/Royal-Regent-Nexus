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
  expect(labels).not.toContain('确认全月对账')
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
    expect(button('确认全月对账').attributes('disabled')).toBeDefined()
    monthlyExport.mockRejectedValueOnce(new Error('download'))
    await button('导出筛选明细 Excel').trigger('click'); await flushPromises()
    expect(monthlyExport).toHaveBeenCalledWith(false, expect.objectContaining({ scope: 'FILTERED', search: 'DN-2' }))
    const priorPeriod = (wrapper.get('[aria-label="本月对账月份"]').element as HTMLInputElement).value
    await button('清空客户/搜索').trigger('click')
    expect(wrapper.emitted('update:search')?.at(-1)).toEqual([''])
    expect((wrapper.get('[aria-label="本月对账月份"]').element as HTMLInputElement).value).toBe(priorPeriod)
    expect(workspaceMock).toHaveBeenCalledTimes(1)
    await wrapper.setProps({ search: '', readOnly: true })
    expect(button('确认全月对账').attributes('disabled')).toBeDefined()
    await wrapper.setProps({ readOnly: false })
    monthlyAction.mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce({})
    await button('确认全月对账').trigger('click'); await flushPromises()
    await button('确认全月对账').trigger('click'); await flushPromises()
    expect(monthlyAction.mock.calls[0]).toEqual(monthlyAction.mock.calls[1])
    expect(monthlyAction).toHaveBeenCalledWith('submit', expect.objectContaining({ expected_version: 1, request_id: expect.any(String) }), false)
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
    const issues = wrapper.get('[aria-label="本月对账明细表"] tr[data-issue]')
    expect(issues.text()).toContain('验收资料待核对')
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
    const action = wrapper.get('[aria-label="本月对账明细表"] tr[data-issue]').findAll('button').find(b => b.text() === '核价 / 改价')!
    expect(wrapper.text()).toContain('当前账号可核对价格')
    expect(wrapper.findAll('button').some(b => b.text() === '确认全月对账')).toBe(false)
    await action.trigger('click')
    expect(wrapper.emitted('open-price')).toEqual([['line-492']])
    await wrapper.setProps({ refreshKey: 1 }); await flushPromises()
    expect(workspaceMock).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[aria-label="本月对账明细表"] tr[data-issue]').exists()).toBe(false)
    expect(wrapper.get('[aria-label="本月对账明细表"]').text()).not.toContain('核价 / 改价')
  } finally { wrapper.unmount() }
})

it('starts in detail and opens correction only for the billed receipt, keeping the full month separate', async () => {
  workspaceMock.mockResolvedValue(settlement({ can_review_prices: true, lines: [
    line({ source_key: 'RECEIPT:priced-3', reference: { kind: 'RECEIPT', id: 'header-1' } }),
    line({ source_key: 'RECEIPT:free', unit_price: '0.0000', amount: '0.00' }),
    line({ source_key: 'RETURN:rt1', kind: 'RETURN', reference: { kind: 'RETURN', id: 'rt1' } }),
    line({ source_key: 'RETURN_REFUND:cash', kind: 'RETURN_REFUND', reference: { kind: 'RETURN', id: 'rt1', refund_id: 'cash' } }),
  ] }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    const detail = wrapper.get('[aria-label="本月对账明细表"]')
    expect(detail.isVisible()).toBe(true)
    const priceButtons = () => detail.findAll('button').filter(button => button.text() === '核价 / 改价')
    expect(priceButtons()).toHaveLength(1)
    await priceButtons()[0]!.trigger('click')
    expect(wrapper.emitted('open-price')).toEqual([['priced-3']])
    await detail.findAll('button').find(button => button.text() === '查看原退款凭证')!.trigger('click')
    expect(wrapper.emitted('open-return')).toEqual([['huaxing', 'rt1', 'cash', { sourceKey: 'RETURN_REFUND:cash', customerKey: '', search: '' }]])
    await wrapper.setProps({ readOnly: true })
    expect(priceButtons()[0]!.attributes('disabled')).toBeDefined()
    await wrapper.findAll('button').find(button => button.text() === '汇总表')!.trigger('click')
    expect(wrapper.find('[aria-label="本月对账明细表"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('按客户汇总')
    expect(wrapper.get('[aria-label="本厂东康总额"]').text()).toContain('1,380.00')
  } finally { wrapper.unmount() }
})

it('requires a reason for reopening and keeps supplier access separate', async () => {
  monthlyAction.mockReset().mockResolvedValue({})
  workspaceMock.mockResolvedValue(settlement({ can_reopen: true, version: 2, status: 'CONFIRMED', read_only: false }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    const button = (text: string) => wrapper.findAll('button').find(b => b.text() === text)!
    await button('重开本月对账').trigger('click')
    expect(button('确认重开').attributes('disabled')).toBeDefined()
    await wrapper.get('textarea').setValue(' 补登漏记的退货 ')
    await button('确认重开').trigger('click')
    await flushPromises()
    expect(monthlyAction).toHaveBeenCalledWith('reopen', expect.objectContaining({
      expected_version: 2, reason: '补登漏记的退货', source_fingerprint: 'fingerprint', factory_id: 'huaxing',
    }), false)
    await wrapper.setProps({ supplier: true })
    await flushPromises()
    expect(button('重开本月对账')).toBeUndefined()
    expect(wrapper.find('input[type="file"]').exists()).toBe(false)
  } finally { wrapper.unmount() }
})

it('confirms an existing supplier signature from the warehouse without a spreadsheet', async () => {
  monthlyAction.mockReset().mockResolvedValue({})
  workspaceMock.mockResolvedValue(settlement({ can_confirm: true, can_dispute: true, version: 5, read_only: false,
    current_submission: { version: 5, status: 'SUBMITTED', first_party: 'SUPPLIER', source_fingerprint: 'fingerprint' } }))
  const wrapper = mount(Component, { props: { factoryId: 'huaxing' } })
  try {
    await flushPromises()
    const button = (text: string) => wrapper.findAll('button').find(b => b.text() === text)!
    expect(wrapper.text()).toContain('东康已确认，待仓库确认')
    expect(wrapper.get('input[type=file]').element.closest('details')?.open).toBe(false)
    await button('提出异议').trigger('click')
    expect(button('确认全月对账').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="取消异议"]').trigger('click')
    await button('确认全月对账').trigger('click')
    await flushPromises()
    expect(monthlyAction).toHaveBeenCalledWith('confirm', expect.objectContaining({ expected_version: 5 }), false)
  } finally { wrapper.unmount() }
})
const prior = {
  version: 3, party: 'SUPPLIER', at: '2026-10-14T12:00', reason: '含退货，核对原价', net: '1380.00',
  lines: [{ ...line({}), after: { quantity: '100', unit_price: '3.10', amount: '310.00' } }],
  next_version: null, next_net: '1370.00', changed: true, review_note: '',
}
function disputed() {
  return settlement({ version: 3, read_only: false, can_submit: true, dispute_history: [prior],
    current_submission: { version: 3, first_party: 'INTERNAL', status: 'DISPUTED', source_fingerprint: 'older', disputed_reason: prior.reason } })
}
it.each([true, false])('disputes only the selected source rows without losing checks on search or leaking them to a whole-month dispute (whole=%s)', async whole => {
  monthlyAction.mockReset().mockResolvedValue({})
  workspaceMock.mockResolvedValue(settlement({ can_confirm: true, can_dispute: true, version: 3, read_only: false }))
  const w = mount(Component, {props: { supplier: true, factories: [{factory_id: 'huaxing'}] }})
  try {
    await flushPromises()
    const click = (s: string) => w.findAll('button').find(b => b.text() === s)!.trigger('click')
    await click('提出异议')
    const send = () => w.findAll('button').find(b => b.text() === '提交异议')!
    const d = w.get('[role="dialog"]')
    await d.get('textarea').setValue('核实原单和退货')
    expect(send().attributes('disabled')).toBeDefined()
    await d.findAll('input[type=checkbox]')[1]!.setValue(true)
    await d.get('input[type=search]').setValue('DN-2')
    await d.get('input[type=checkbox]').setValue(true)
    expect(d.text()).toContain('已选 2 条')
    if (whole) await d.get('input[value=month]').setValue()
    await click('提交异议')
    await flushPromises()
    const [action, body, supplier] = monthlyAction.mock.calls[0]!
    expect(action).toBe('dispute')
    expect(supplier).toBe(true)
    expect(body.source_keys).toEqual(whole ? undefined : ['RECEIPT:2', 'RECEIPT:3'])
    expect(body.reason).toBe('核实原单和退货')
  } finally { w.unmount() }
})

it.each(['', '对照原送货凭证已调整'])('reviews disputed originals, allows offline resolution without requiring notes and signs only explicitly (%s)', async note => {
  monthlyAction.mockReset().mockResolvedValue({})
  workspaceMock.mockResolvedValue(disputed())
  const w = mount(Component, { props: {factoryId:'huaxing'}, attachTo: document.body })
  try {
    await flushPromises()
    const click = (s: string) => w.findAll('button').find(b => b.text() === s)!.trigger('click')
    await click('查看异议并核对')
    expect(monthlyAction).not.toHaveBeenCalled()
    const d = w.get('[role="dialog"]')
    expect(d.text()).toContain(prior.reason)
    expect(d.get('article').element.closest('details')).toBeNull()
    expect(d.text()).toContain('如有差错，请先更正原单')
    expect(d.text()).toContain('若双方已核实当前账单无误')
    expect(d.text()).toContain('310.00')
    await click('前往核对')
    await flushPromises()
    expect(document.activeElement?.getAttribute('data-source-key')).toBe('RECEIPT:1')
    expect(monthlyAction).not.toHaveBeenCalled()
    await click('查看异议并核对')
    if (note) await w.get('[role="dialog"] textarea').setValue(note)
    await click('已核实，确认全月对账')
    await flushPromises()
    expect(monthlyAction).toHaveBeenCalledTimes(1)
    expect(monthlyAction).toHaveBeenCalledWith('submit',expect.objectContaining({expected_version:3,reason:''}),false)
    expect(monthlyAction.mock.calls[0]![1].review_note).toBe(note || undefined)
  } finally { w.unmount() }
})

it('shows the selected delivery and return as distinct effects, without inferring a resolution', async () => {
  const reason = '请核实这笔退货的货款是否已经扣减，避免重复扣款。'
  const selected = [
    line({ document_no: 'DN-A02', quantity: '50', unit_price: '4.00', amount: '200.00' }),
    line({ source_key: 'RETURN:2', kind: 'RETURN', document_no: 'RT-A02', quantity: '5', unit_price: '4.00', amount: '20.00' }),
  ]
  const record = { ...prior, reason, net: '480.00', next_version: 4, next_net: '480.0', changed: false,
    lines: selected.map(row => ({ ...row, after: { ...row } })) }
  workspaceMock.mockResolvedValue(settlement({ lines: selected, confirmed_versions: [4], dispute_history: [record] }))
  const w = mount(Component, { props: { factoryId: 'huaxing' }, attachTo: document.body })
  try {
    await flushPromises()
    const recordRow = w.get('details:has(> article)')
    const summary = recordRow.get('summary')
    expect(recordRow.attributes('open')).toBeUndefined()
    expect(summary.text()).toContain(reason)
    expect(summary.text()).toContain('金额未变')
    expect(summary.text()).toContain('双方已重新确认')
    expect(summary.text()).not.toContain('480.00')
    await summary.trigger('click')
    expect(recordRow.attributes('open')).toBeDefined()
    const history = recordRow.get('article')
    expect(history.text()).toContain(reason)
    expect(history.text()).toContain('金额未变')
    expect(history.text()).toContain('第 4 版 · 双方已重新确认')
    expect(history.find('table').exists()).toBe(false)
    expect(history.find('details').exists()).toBe(false)
    await history.get('button[aria-label*="RT-A02"]').trigger('click')
    await flushPromises()
    expect(document.activeElement?.getAttribute('data-source-key')).toBe('RETURN:2')
    const rows = history.findAll('li')
    expect(rows[0]!.text()).toContain('送货单 DN-A02')
    expect(rows[0]!.text()).toContain('计入货款 200.00元')
    expect(rows[1]!.text()).toContain('退货单 RT-A02')
    expect(rows[1]!.text()).toContain('5 个 · 单价 4.00元')
    expect(rows[1]!.text()).toContain('退货扣减 20.00元')
    expect(history.text()).toContain('未填写')
    expect(history.text()).not.toContain('已解决')
    await summary.trigger('click')
    expect(recordRow.attributes('open')).toBeUndefined()
  } finally { w.unmount() }
})

it('shows only changed fields, links duplicate document numbers by source and distinguishes one signature from two', async () => {
  const a = line({ document_no: 'DN-A02', quantity: '50', unit_price: '4.00', amount: '200' })
  const b = line({ document_no: 'DN-A02', source_key: 'RECEIPT:2' })
  const correction = { ...a, unit_price: '4.50', amount: '225' }
  const record = { ...prior, net: '480', next_version: 4, next_net: '505',
    lines: [{ ...a, after: correction }, { ...b, after: { ...b, quantity: '100.0000' } }] }
  workspaceMock.mockResolvedValue(settlement({ lines: [correction, b], dispute_history: [record], confirmed_versions: [2],
    current_submission: { version: 4, status: 'SUBMITTED', first_party: 'INTERNAL', source_fingerprint: 'fingerprint' } }))
  const w = mount(Component, { props: { factoryId: 'huaxing' }, attachTo: document.body })
  try {
    await flushPromises()
    const summary = w.get('details:has(> article) > summary')
    expect(summary.text()).toContain('DN-A02')
    expect(summary.text()).toContain('单价 4.00元 → 4.50元')
    expect(summary.text()).toContain('应结 480.00元 → 505.00元')
    expect(summary.text()).toContain('仓库已确认，待东康确认')
    await summary.trigger('click')
    const history = w.get('details:has(article) article')
    const rows = history.findAll('tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0]!.findAll('td').map(cell => cell.text())).toEqual(['4.00元', '4.50元'])
    expect(rows[1]!.findAll('td').map(cell => cell.text())).toEqual(['200.00元', '225.00元'])
    expect(history.text()).toContain('第 4 版 505.00元')
    expect(history.text()).toContain('仓库已确认，待东康确认')
    expect(history.text()).not.toContain('双方已重新确认')
    const links = history.findAll('button')
    expect(links[0]!.text()).not.toBe(links[1]!.text())
    await links[1]!.trigger('click')
    await flushPromises()
    expect(document.activeElement?.getAttribute('data-source-key')).toBe('RECEIPT:2')
  } finally { w.unmount() }
})

it('keeps the reviewed version and note, including a missing return and an added-back cash refund', async () => {
  const refund = line({ source_key: 'REFUND:1', kind: 'RETURN_REFUND', document_no: 'CASH-1', amount: '20.00' })
  const missing = line({ source_key: 'RETURN:1', kind: 'RETURN', document_no: 'RT-1', amount: null })
  const checked = { ...prior, next_version: 4, next_net: prior.net, review_note: '已看到账凭证',
    lines: [{ ...missing, after: null }, { ...refund, after: { ...refund } }] }
  workspaceMock.mockResolvedValue(settlement({ dispute_history: [checked, { ...prior, version: 4, lines: [], next_net: null }] }))
  const w = mount(Component, { props: { supplier: true, factories: [{ factory_id: 'huaxing' }] } })
  try {
    await flushPromises()
    const [history, whole] = w.findAll('details:has(article) article')
    expect(history!.text()).toContain('已看到账凭证')
    expect(history!.text()).toContain('再次提出异议')
    expect(history!.text()).toContain('金额未变')
    expect(history!.text()).toContain('月账依据有变化')
    expect(history!.text()).toContain('退货扣减 待核实')
    expect(history!.text()).toContain('第 4 版已无此行')
    expect(history!.text()).toContain('现金退款加回 20.00元')
    expect(whole!.text()).toContain('整月对账，未指定单据')
    expect(whole!.text()).toContain('金额待核实')
    expect(whole!.text()).not.toContain('金额未变')
  } finally { w.unmount() }
})

it('keeps prior disputes separate from confirmed versions and clears a review when the period changes', async () => {
  monthlyAction.mockReset()
  workspaceMock.mockResolvedValueOnce(disputed()).mockResolvedValueOnce(settlement({ period:'2030-02' }))
  const w = mount(Component, { props: { factoryId:'huaxing' } })
  try {
    await flushPromises()
    expect(w.text()).toContain('异议与更正记录')
    expect(w.text()).not.toContain('历史确认记录')
    await w.findAll('button').find(b => b.text() === '查看异议并核对')!.trigger('click')
    await w.get('[aria-label="本月对账月份"]').setValue('2030-02')
    await flushPromises()
    expect(w.find('[role="dialog"]').exists()).toBe(false)
    expect(w.text()).not.toContain(prior.reason)
    expect(monthlyAction).not.toHaveBeenCalled()
  } finally { w.unmount() }
})
