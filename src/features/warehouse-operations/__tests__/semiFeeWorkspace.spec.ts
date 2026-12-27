import { beforeEach, afterEach, describe, it, expect, vi } from 'vitest'
import { mount, flushPromises, DOMWrapper, type VueWrapper } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { reactive } from 'vue'
import SemiFeeWorkspace from '../SemiFeeWorkspace.vue'
const apis = vi.hoisted(() => ({
  view: vi.fn(),
  quotes: vi.fn(),
  submit: vi.fn(),
  download: vi.fn(),
  catalog: vi.fn(),
  supplierPreview: vi.fn(),
}))
vi.mock('@/api/semiFees', () => ({
  semiFeesApi: {
    view: apis.view,
    quotes: apis.quotes,
    submit: apis.submit,
    download: apis.download,
    supplierPreview: apis.supplierPreview,
  },
}))
vi.mock('@/api/semiMaster', () => ({ semiMasterApi: { catalog: apis.catalog } }))
const model = vi.hoisted(() => ({ auth: undefined as any }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => model.auth }))
let w: VueWrapper | undefined
const report = (source: string) => ({
  revision: 4,
  rows: [
    {
      id: source,
      task_id: 'T',
      task_no: source,
      source_no: source,
      source_line: '001',
      item_code: '00017',
      item_name: '虚构物料',
      unit: '只',
      quantity: '7',
      kind: 'NORMAL',
      business_date: '2026-08-01',
      processor: '模拟加工方',
      processor_id: 'P',
      rate: '2.5',
      amount: '17.50',
      free: false,
      quote_id: 'Q',
      price_basis: '明确按实际点收',
      pricing_basis: '按实际点收（待检不等于合格）',
      quality_status: 'PENDING_INSPECTION',
      price_date: '2026-08-01',
      confirmed: false,
      reversed: false,
    },
  ],
  pending_count: 0,
  known_signed_amount: '17.50',
  confirmed_payable: '0',
  processing_amount: '17.50',
  deduction_amount: '0',
  quotes: [],
  tasks: [],
  events: [],
  permissions: { read: true, maintain: true, confirm: true },
})
beforeEach(() => {
  vi.resetAllMocks()
  sessionStorage.clear()
  model.auth = reactive({
    currentUser: { id: 'supervisor-a' },
    authorizationVersion: 1,
    isConfirmingSession: false,
    role: 'supervisor',
    can: (permission: string) => model.auth.role === 'supervisor' || permission === 'semi_operations:read',
  })
  apis.catalog.mockResolvedValue({ records: [] })
  const pinia = createPinia()
  setActivePinia(pinia)
  w = mount(SemiFeeWorkspace, {
    attachTo: document.body,
    global: { plugins: [pinia], stubs: { RouterLink: { template: '<a><slot /></a>' } } },
  })
})
afterEach(() => {
  w?.unmount()
  sessionStorage.clear()
})
describe('R4 fee scope', () => {
  it('does not show a late old fee response after switching employee and read rights', async () => {
    let resolveOld: (v: unknown) => void = () => {}
    apis.view.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveOld = resolve
        }),
    )
    await w!
      .findAll('button')
      .find((b) => b.text() === '查看加工费用')!
      .trigger('click')
    model.auth.currentUser = { id: 'keeper-b' }
    model.auth.role = 'keeper'
    model.auth.authorizationVersion++
    await flushPromises()
    resolveOld(report('OLD-PRIVATE'))
    await flushPromises()
    expect(w!.text()).not.toContain('OLD-PRIVATE')
    expect(w!.text()).not.toContain('确认应付')
    apis.view.mockResolvedValue(report('NEW-ORDER'))
    model.auth.role = 'supervisor'
    model.auth.currentUser = { id: 'supervisor-c' }
    model.auth.authorizationVersion++
    await flushPromises()
    expect(w!.text()).toContain('NEW-ORDER')
    expect(w!.text()).not.toContain('OLD-PRIVATE')
    expect(w!.get('.fee-lines tbody').text()).toContain('待检')
    expect(w!.get('.fee-lines tbody').text()).not.toContain('不等于合格')
    expect(apis.submit).not.toHaveBeenCalled()
  })
  it('keeps archived original read-only and does not allow payable confirmation', async () => {
    apis.view.mockResolvedValue({
      ...report('ARCHIVE-01'),
      archive_status: 'ARCHIVED',
      archive_current: true,
      archive_version: 'V1',
      month: '2026-08',
    })
    await w!.setProps({ month: '2026-08', archiveVersion: 'V1' })
    await w!
      .findAll('button')
      .find((b) => b.text() === '查看加工费用')!
      .trigger('click')
    await flushPromises()
    expect(w!.text()).toContain('当前有效费用签时原件')
    expect(w!.findAll('button').some((b) => b.text() === '确认应付')).toBe(false)
    expect(w!.findAll('button').some((b) => b.text() === '导出费用明细')).toBe(true)
    expect(apis.submit).not.toHaveBeenCalled()
  })

  it('requires processing party and cutoff, shows whole bill, and never exposes legacy per-line confirmation', async () => {
    apis.view.mockResolvedValue(report('BILL-1'))
    apis.catalog.mockResolvedValue({
      records: [
        {
          id: 'P',
          kind: 'PARTNER',
          partner_type: 'EXTERNAL_PROCESSOR',
          status: 'ACTIVE',
          code: 'P',
          name: '模拟加工方',
        },
      ],
    })
    await w!.setProps({ allowCompare: true, month: '2026-08' })
    await w!
      .findAll('button')
      .find((b) => b.text() === '核对加工厂账单')!
      .trigger('click')
    await flushPromises()
    expect(w!.findAll('button').some((b) => b.text() === '确认应付')).toBe(false)
    expect(
      w!
        .findAll('button')
        .find((b) => b.text() === '建立本厂截止日账单')!
        .attributes(),
    ).toHaveProperty('disabled')
    await w!.get('.fee-filters select').setValue('P')
    await flushPromises()
    await w!.findAll('.fee-filters input[type=date]')[1]!.setValue('2026-08-06')
    await flushPromises()
    expect(apis.view).toHaveBeenLastCalledWith(
      expect.objectContaining({ processor_id: 'P', date_from: '2026-08-01', date_to: '2026-08-06' }),
      false,
    )
    await w!
      .findAll('button')
      .find((b) => b.text() === '建立本厂截止日账单')!
      .trigger('click')
    await flushPromises()
    const modal = document.body.querySelector('#semi-fee-command')!
    expect(modal.textContent).toContain('BILL-1')
    expect(modal.textContent).toContain('未报账')
    expect(apis.submit).not.toHaveBeenCalled()
  })
  it('previews exact supplier paper without submitting, keeps invalid rows visible and discards late upload after cancel', async () => {
    apis.view.mockResolvedValue(report('BILL-1'))
    apis.catalog.mockResolvedValue({
      records: [
        {
          id: 'P',
          kind: 'PARTNER',
          partner_type: 'EXTERNAL_PROCESSOR',
          status: 'ACTIVE',
          code: 'P',
          name: '模拟加工方',
        },
      ],
    })
    await w!.setProps({ allowCompare: true, month: '2026-08' })
    await w!
      .findAll('button')
      .find((b) => b.text() === '核对加工厂账单')!
      .trigger('click')
    await flushPromises()
    await w!.get('.fee-filters select').setValue('P')
    await flushPromises()
    await w!.findAll('.fee-filters input[type=date]')[1]!.setValue('2026-08-06')
    await flushPromises()
    const open = async () => {
      await w!
        .findAll('button')
        .find((b) => b.text() === '建立本厂截止日账单')!
        .trigger('click')
      await flushPromises()
    }
    await open()
    expect(document.body.textContent).toContain('选择 Excel 文件')
    expect(document.body.textContent).toContain('尚未选择文件')
    const file = new File(['synthetic'], 'supplier.xlsx')
    Object.defineProperty(file, 'arrayBuffer', { value: async () => new Uint8Array([1, 2]).buffer })
    const change = () => {
      const input = document.body.querySelector('input[type=file]') as HTMLInputElement
      Object.defineProperty(input, 'files', { value: [file], configurable: true })
      input.dispatchEvent(new Event('change', { bubbles: true }))
    }
    const preview = {
      filename: 'supplier.xlsx',
      source_no: '00001',
      supplier_total: '17.50',
      detail_total: '17.50',
      total_ok: true,
      rows: [
        {
          row: 4,
          id: 'BILL-1',
          task_no: 'BILL-1',
          source_no: 'BILL-1',
          source_line: '001',
          supplier_amount: '17.50',
          system_amount: '17.50',
          status: 'MATCHED',
          reason: '相符',
        },
      ],
      missing: [],
      can_save: true,
      unresolved_count: 0,
      unresolved_total: '0',
      token: 'token',
    }
    const entered = new DOMWrapper(document.body).get<HTMLInputElement>('input[placeholder="未报账请留空"]')
    await entered.setValue('18.70')
    apis.supplierPreview.mockResolvedValue({
      ...preview,
      can_save: false,
      rows: [{ ...preview.rows[0], id: undefined, status: 'DUPLICATE', reason: '原表重复' }],
      unresolved_count: 1,
    })
    change()
    await flushPromises()
    expect(document.body.textContent).toContain('已选：supplier.xlsx')
    expect(document.body.textContent).toContain('原表重复')
    expect((document.body.querySelector('button[form="semi-fee-command"]') as HTMLButtonElement).disabled).toBe(true)
    const clear = () =>
      Array.from(document.body.querySelectorAll('button'))
        .find((b) => b.textContent?.includes('清除导入'))!
        .click()
    clear()
    await flushPromises()
    expect(document.body.textContent).not.toContain('原表重复')
    expect(entered.element.value).toBe('18.70')
    await entered.setValue('')
    apis.supplierPreview.mockResolvedValue(preview)
    change()
    await flushPromises()
    expect(document.body.textContent).toContain('00001')
    expect(document.body.textContent).not.toContain('相符 · 相符')
    expect((document.body.querySelector('input[placeholder="未报账请留空"]') as HTMLInputElement).value).toBe('17.50')
    expect(apis.submit).not.toHaveBeenCalled()
    let release: (x: unknown) => void = () => {}
    apis.supplierPreview.mockImplementation(() => new Promise((r) => (release = r)))
    change()
    await flushPromises()
    Array.from(document.body.querySelectorAll('button'))
      .find((b) => b.textContent?.includes('取消 / 返回核对'))!
      .click()
    await flushPromises()
    expect(document.body.querySelector('#semi-fee-command')).toBeNull()
    release(preview)
    await flushPromises()
    await open()
    expect(document.body.textContent).not.toContain('00001')
    const zero = new DOMWrapper(document.body).get<HTMLInputElement>('input[placeholder="未报账请留空"]')
    await zero.setValue('0')
    Array.from(document.body.querySelectorAll('button'))
      .find((b) => b.textContent?.includes('取消 / 返回核对'))!
      .click()
    await flushPromises()
    expect(document.body.textContent).toContain('放弃本次填写')
    expect(zero.element.value).toBe('0')
    expect(apis.submit).not.toHaveBeenCalled()
  })
})

it('opens the existing bill view directly from the monthly entry without a write and distinguishes opening totals', async () => {
  const r = report('OPEN-1200')
  Object.assign(r.rows[0], {
    kind: 'OPENING_FEE',
    fee_total_basis: true,
    rate: null,
    amount: '1200',
    pricing_basis: '期初未结原报总额',
  })
  apis.view.mockResolvedValue(r)
  await w!.setProps({ allowCompare: true, month: '2026-08', openOnEntry: true })
  await flushPromises()
  expect(w!.text()).toContain('期初原报总额')
  expect(w!.text()).not.toContain('本次返修总额')
  expect(apis.submit).not.toHaveBeenCalled()
})

it('distinguishes finance-pending opening balances in the whole supplier bill, not as a quote', async () => {
  const r = report('FINANCE-PENDING')
  Object.assign(r.rows[0], {
    kind: 'OPENING_FEE',
    fee_total_basis: true,
    rate: null,
    amount: null,
    pricing_basis: '财务状态待核',
  })
  r.pending_count = 1
  apis.view.mockResolvedValue(r)
  apis.catalog.mockResolvedValue({
    records: [
      { id: 'P', kind: 'PARTNER', partner_type: 'EXTERNAL_PROCESSOR', status: 'ACTIVE', code: 'P', name: '模拟加工方' },
    ],
  })
  await w!.setProps({ allowCompare: true, month: '2026-08', openOnEntry: true })
  await flushPromises()
  await w!.get('.fee-filters select').setValue('P')
  await flushPromises()
  await w!.findAll('.fee-filters input[type=date]')[1]!.setValue('2026-08-06')
  await flushPromises()
  await w!
    .findAll('button')
    .find((b) => b.text() === '建立本厂截止日账单')!
    .trigger('click')
  await flushPromises()
  const row = document.body.querySelector('.fee-bill-line')!
  expect(row.textContent).toContain('应核 待财务核实')
  expect(row.textContent).not.toContain('待核价')
  expect(apis.submit).not.toHaveBeenCalled()
})

it('reads only quotes in partner maintenance, binds an unused original, and submits no statement information', async () => {
  const original = {
    id: 'Q1',
    processor_id: 'P',
    processor: '模拟加工方',
    item_code: '00017',
    unit: '只',
    process_state: '待包装',
    purpose: '缝制',
    effective_date: '2026-08-03',
    amount: '2.4',
    reason: '报价单',
  }
  apis.quotes.mockResolvedValue({
    revision: 7,
    quotes: [
      original,
      { ...original, id: 'Q2', referenced: true, item_code: '09136' },
      { ...original, id: 'Q3', locked: true },
    ],
  })
  await w!.setProps({ mode: 'quotes', openOnEntry: true, initialProcessor: 'P' })
  await flushPromises()
  expect(apis.view).not.toHaveBeenCalled()
  expect(apis.quotes).toHaveBeenLastCalledWith('P')
  expect(w!.text()).not.toContain('整张账单')
  await w!.setProps({ quoteSearch: '09136 缝制' })
  expect(w!.text()).toContain('09136')
  expect(w!.text()).not.toContain('00017')
  await w!.setProps({ quoteSearch: '00017' })
  const buttons = w!.findAll('button').filter((b) => b.text() === '作废报价')
  expect(buttons).toHaveLength(1)
  await buttons[0]!.trigger('click')
  await w!.setProps({ quoteSearch: '09136' })
  const form = document.querySelector<HTMLFormElement>('#semi-fee-command')!
  expect(form.textContent).toContain('模拟加工方')
  expect(form.textContent).toContain('00017')
  expect(form.querySelector('select')).toBeNull()
  const reason = form.querySelector('textarea')!
  reason.value = '原单小数点误写'
  reason.dispatchEvent(new Event('input', { bubbles: true }))
  form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  await flushPromises()
  expect(apis.submit).toHaveBeenCalledWith(
    expect.objectContaining({
      action: 'VOID_QUOTE',
      processor_id: 'P',
      target_id: 'Q1',
      expected_revision: 7,
      reason: '原单小数点误写',
    }),
  )
})

it('keeps disputed-only results separate from full statements and totals', async () => {
  const data = report('正常行')
  apis.view.mockResolvedValue({
    ...data,
    rows: [...data.rows, { ...data.rows[0], id: '争议', task_no: '暂挂原单', source_no: '争议行', disputed: true }],
  })
  await w!.setProps({ mode: 'report', allowCompare: true, disputesOnly: true, openOnEntry: true })
  await flushPromises()
  expect(w!.text()).toContain('暂挂原单')
  expect(w!.text()).not.toContain('正常行')
  expect(w!.find('.fee-bill').exists()).toBe(false)
  expect(w!.text()).not.toContain('合计净额')
  expect(w!.text()).toContain('导出所选期间全部费用')
})

function singleRepair() {
  const data = report('RK-FX-01')
  return {
    ...data,
    pending_count: 1,
    tasks: [{ id: 'R', kind: 'REWORK_SEND', source_no: 'SX-01', processor: '乙厂', processor_id: 'B' }],
    rows: [
      {
        ...data.rows[0],
        id: 'RR',
        kind: 'REWORK',
        task_id: 'R',
        task_no: 'SX-01',
        rework_send_id: 'R',
        anchor_kind: 'REWORK_SEND',
        processor: '乙厂',
        processor_id: 'B',
        rate: null,
        amount: null,
        quantity: '2',
        pricing_basis: '返修费用待核',
        price_basis: '按本次总额核对',
      },
    ],
  }
}

it.each(['免费', '收费'])('keeps the physical receipt and records %s only on the anchored return', async (label) => {
  apis.view.mockResolvedValue(singleRepair())
  await w!.setProps({ taskId: 'R', sourceId: 'RR', openOnEntry: true, allowCompare: true, mode: 'report' })
  await flushPromises()
  expect(w!.text()).toContain('SX-01')
  expect(w!.text()).toContain('返回本次返修回仓')
  expect(w!.text()).not.toContain('最低费待审测算')
  expect(w!.text()).not.toContain('赔偿扣款')
  expect(apis.view).toHaveBeenCalledWith(expect.objectContaining({ task_id: 'R' }), false)
  await w!
    .findAll('button')
    .find((b) => b.text() === label)!
    .trigger('click')
  await flushPromises()
  const body = new DOMWrapper(document.body)
  const form = body.get('#semi-fee-command')
  expect(form.text()).toContain('乙厂')
  expect(form.text()).toContain('RK-FX-01')
  expect(form.find('input[type=checkbox]').exists()).toBe(false)
  await form.trigger('submit')
  expect(apis.submit).not.toHaveBeenCalled()
  const charge = label === '收费'
  if (charge) {
    await form.get('input[inputmode=decimal]').setValue('12.006')
    await form.get('textarea').setValue('凭双方确认函')
    await form.trigger('submit')
    expect(apis.submit).not.toHaveBeenCalled()
    await form.get('input[inputmode=decimal]').setValue('12.00')
  } else {
    expect(form.find('input[inputmode=decimal]').exists()).toBe(false)
    await form.get('textarea').setValue('凭双方确认函')
  }
  await form.trigger('submit')
  await flushPromises()
  expect(apis.submit).toHaveBeenCalledTimes(1)
  expect(apis.submit).toHaveBeenCalledWith(
    expect.objectContaining({
      task_id: 'R',
      processor_id: 'B',
      target_id: 'RR',
      action: charge ? 'PRICE' : 'FREE_REWORK',
      amount: charge ? '12.00' : '0',
      free: !charge,
      reason: '凭双方确认函',
    }),
  )
})

it('gives the clerk a repair comparison without exposing price changes or approval', async () => {
  model.auth.role = 'keeper'
  model.auth.can = (key: string) => ['semi_operations:operate', 'semi_operations:read'].includes(key)
  apis.view.mockResolvedValue(singleRepair())
  await w!.setProps({ taskId: 'R', sourceId: 'RR', openOnEntry: true, allowCompare: true, mode: 'report' })
  await flushPromises()
  const buttons = w!.findAll('button').map((b) => b.text())
  expect(buttons).toContain('暂挂争议')
  for (const forbidden of ['免费', '收费', '赔偿扣款', '一次确认本张应付']) expect(buttons).not.toContain(forbidden)
  expect(apis.view).toHaveBeenCalledWith(expect.objectContaining({ task_id: 'R' }), true)
  expect(apis.submit).not.toHaveBeenCalled()
})

it('keeps a locked original read-only on the cross-month repair link and hides the unrelated factory task action', async () => {
  apis.view.mockResolvedValue({ ...singleRepair(), locked_through: '2026-09' })
  await w!.setProps({ taskId: 'R', sourceId: 'RR', openOnEntry: true, allowCompare: true, mode: 'report' })
  await flushPromises()
  expect(w!.text()).toContain('已锁账')
  expect(w!.text()).toContain('返回本次返修回仓')
  expect(w!.findAll('button').filter((b) => ['收费', '免费', '核报账', '暂挂争议'].includes(b.text()))).toHaveLength(0)
  expect(apis.submit).not.toHaveBeenCalled()
})

it('holds a supplier excess only with agreement, resets on a new amount and preserves the original claim', async () => {
  const r = report('X72')
  apis.view.mockResolvedValue({
    ...r,
    rows: [{ ...r.rows[0], quantity: '1010', billable_quantity: '1000', rate: '2', amount: '2000.00' }],
  })
  apis.catalog.mockResolvedValue({
    records: [
      { id: 'P', kind: 'PARTNER', partner_type: 'EXTERNAL_PROCESSOR', status: 'ACTIVE', code: 'P', name: '模拟加工方' },
    ],
  })
  await w!.setProps({ allowCompare: true, month: '2026-08', openOnEntry: true })
  await flushPromises()
  await w!.get('.fee-filters select').setValue('P')
  await flushPromises()
  await w!.findAll('.fee-filters input[type=date]')[1]!.setValue('2026-08-06')
  await flushPromises()
  await w!
    .findAll('button')
    .find((b) => b.text() === '建立本厂截止日账单')!
    .trigger('click')
  await flushPromises()
  const body = new DOMWrapper(document.body)
  const form = body.get('#semi-fee-command')
  const input = form.get('.fee-bill-line input[inputmode=decimal]')
  const checks = () => form.findAll('.fee-bill-line input[type=checkbox]')
  await input.setValue('2020')
  await checks()[0]!.setValue(true)
  expect(form.text()).toContain('整行暂挂')
  expect(form.text()).toContain('只暂挂多报的 20.00 元')
  await checks()[1]!.setValue(true)
  expect(form.text()).toContain('本次认可 1 笔，共 2000.00 元')
  await input.setValue('2010')
  expect(form.text()).toContain('整行暂挂')
  await input.setValue('2020')
  await checks()[1]!.setValue(true)
  const originals = form.findAll('fieldset > label > input').filter((i) => i.attributes('type') !== 'date')
  await originals[0]!.setValue('H72')
  await originals[1]!.setValue('2020')
  await form.get('.fee-bill-line input[maxlength="1000"]').setValue('双方原价签认')
  await form.get('textarea').setValue('核实原单')
  apis.submit.mockResolvedValue({ id: 'S72' })
  await form.trigger('submit')
  await flushPromises()
  expect(apis.submit.mock.calls.at(-1)?.[0]).toMatchObject({
    supplier_total: '2020',
    statement_lines: [
      { id: 'X72', supplier_amount: '2020', agreed_amount: '2000.00', disputed: true, reason: '双方原价签认' },
    ],
  })
})

it('compares billed cents exactly and keeps an existing dispute when entering the whole statement', async () => {
  const r = report('RK-01')
  const lines = [
    { ...r.rows[0], id: 'A', amount: '17.60' },
    { ...r.rows[0], id: 'B', amount: '-0.10', kind: 'DEDUCTION' },
    { ...r.rows[0], id: 'C', disputed: true, dispute_reason: '加工方正在复核', amount: '1.99' },
  ]
  apis.view.mockResolvedValue({ ...r, rows: lines })
  apis.catalog.mockResolvedValue({
    records: [
      { id: 'P', kind: 'PARTNER', partner_type: 'EXTERNAL_PROCESSOR', status: 'ACTIVE', code: 'P', name: '模拟加工方' },
    ],
  })
  await w!.setProps({ allowCompare: true, month: '2026-08', openOnEntry: true })
  await flushPromises()
  await w!.get('.fee-filters select').setValue('P')
  await flushPromises()
  await w!.findAll('.fee-filters input[type=date]')[1]!.setValue('2026-08-06')
  await flushPromises()
  await w!
    .findAll('button')
    .find((b) => b.text() === '建立本厂截止日账单')!
    .trigger('click')
  await flushPromises()
  const body = new DOMWrapper(document.body)
  const inputs = body.findAll('.fee-bill-line input[inputmode=decimal]')
  const form = body.get('#semi-fee-command')
  expect(body.findAll('.fee-bill-line input[type=checkbox]')[2]!.attributes('disabled')).toBeDefined()
  await inputs[0]!.setValue('1.999')
  expect(body.text()).toContain('精确到分')
  await inputs[0]!.setValue('17.60')
  await inputs[1]!.setValue('-0.10')
  await inputs[2]!.setValue('1.99')
  expect(form.text()).toContain('厂方明细合计 19.49 元')
  expect(form.text()).toContain('本次相符 2 笔，共 17.50 元')
  const originals = form.findAll('fieldset > label > input').filter((i) => i.attributes('type') !== 'date')
  await originals[0]!.setValue('Z-01')
  await originals[1]!.setValue('19.50')
  expect(body.text()).toContain('多 0.01 元')
  await form.trigger('submit')
  expect(apis.submit).not.toHaveBeenCalled()
})
