import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { cartonPositionsApi } from '@/api/cartonPositions'
import Component from '../CartonSupplierReceiving.vue'
import { purchasePending, receiptTotal, retainedReceipts } from '@/features/carton-procurement/receiptQuantities'
import type { PortalWorkspace, ShipmentLine } from '@/api/cartonSupplierPortal'
import type { UnifiedDelivery } from '@/api/cartonUnifiedDeliveries'
import { isSupplierOrderSource, supplierPaperCompatible, type SupplierOrderSource } from '@/features/carton-procurement/supplierOrderSource'

const api = vi.hoisted(() => ({ workspace: vi.fn(), receiptOptions: vi.fn(), linkShipmentLine: vi.fn(), receive: vi.fn(), linkReceipt: vi.fn(), changeNonArrival: vi.fn() }))
const can = vi.hoisted(() => vi.fn((_permission: string) => true))
const authState = reactive({ currentUser: { id: 'warehouse', identity: { employment_epoch: 1, effective_context_key: 'original' } }, authorizationVersion: 1, authzMode: 'enforce' })
const unified = vi.hoisted(() => ({ list: vi.fn(), reopenShortfall: vi.fn() }))
vi.mock('@/api/cartonUnifiedDeliveries', async original => ({ ...await original<typeof import('@/api/cartonUnifiedDeliveries')>(), cartonUnifiedDeliveriesApi: unified }))
vi.mock('@/api/cartonSupplierPortal', () => ({ cartonSupplierPortalApi: api }))
vi.mock('@/api/cartonPositions', () => ({ cartonPositionsApi: { locations: vi.fn(async () => [{ id: 'BIN', factory_id: 'huaxing', status: 'ACTIVE', warehouse: 'A', bin_code: '01' }]) } }))
vi.mock('@/api/cartonProcurement', () => ({ cartonProcurementApi: { listCustomers: vi.fn(async () => [{ customer_code: 'CUSTOMER', customer_name: '客户', status: 'ACTIVE' }]) } }))
vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ can,
  get currentUser() { return authState.currentUser }, get authorizationVersion() { return authState.authorizationVersion }, get authzMode() { return authState.authzMode } }) }))
vi.mock('@/stores/app', () => ({ useAppStore: () => ({ activeProductionFactory: { id: 'huaxing' } }) }))
const route = reactive({ query: {} as Record<string, string> })
vi.mock('vue-router', () => ({ useRoute: () => route }))

const options = { props: { factoryId: 'huaxing' }, global: { stubs: { CartonReceiptAllocations: true, CartonSplitReceiptReview: true } } }
function sourceLine(id = 'SOURCE', patch: Partial<ShipmentLine> = {}): ShipmentLine {
  return { id, source_type: 'AD_HOC_REVIEW', order_line_id: null, order_no: '', contract_no: 'CONTRACT', item_no: 'ITEM',
    customer_po: 'PO', customer_name: '', child_no: '', packaging_type: '普通箱', paper_quality: 'A=B', specification: '19.875X11.25X15.375inch',
    unit: '个', quantity: '836', unit_price: '3.22', delivery_unit_price: '3.22', currency: 'CNY', ...patch }
}
function fixture(): PortalWorkspace {
  return { factory_id: 'huaxing', supplier_name: '东康', orders: [{ id: 'ORDER', order_no: 'CT-ORDER', customer_code: 'CUSTOMER', customer_name: '客户', revision: 2,
    contract_no: 'CONTRACT', item_no: 'ITEM', customer_po: 'PO', product_name: '产品', status: 'PENDING_SUPPLIER', issue_id: 'ISSUE', document_no: 'CT-ORDER-P00',
    order_date: '2026-10-14', planned_date: '2026-10-20', awaiting_issue: false, attachments: [], lines: [{ id: 'PAPER', line_no: 1, child_no: 'CT-ORDER/01',
      packaging_type: '外箱', paper_quality: 'A=B', specification: '19.875*11.25*15.375', dimension_unit: 'inch', unit: '个', required_quantity: '2000', received_quantity: '0',
      in_transit_quantity: '0', remaining_to_ship: '2000', accepted: false, commitment_revision: 0, promised_date: '' }] }],
    shipments: [{ id: 'SHIPMENT', delivery_note_no: 'DN-1', delivery_date: '2026-10-12', revision: 3, status: 'SENT', created_at: '', confirmed_at: '', acceptance_date: null,
      acceptance_lines: [], lines: [sourceLine(), sourceLine('PARTITION', { packaging_type: '隔板', specification: '10*20cm', quantity: '1600' }),
        sourceLine('OTHER-ITEM', { contract_no: 'OTHER', item_no: 'OTHER' }), sourceLine('OTHER-PO', { customer_po: 'ANOTHER-PO' })] },
      { id: 'OTHER-SHIPMENT', delivery_note_no: 'DN-2', delivery_date: '2026-10-13', revision: 1, status: 'SENT', created_at: '', confirmed_at: '', acceptance_date: null, acceptance_lines: [],
        lines: [sourceLine('OTHER-NOTE')] }] }
}
const button = (wrapper: ReturnType<typeof mount>, text: string) => wrapper.get('[aria-label="送货单 DN-1 操作"]').findAll('button').find(row => row.text() === text)!
async function fillRemaining(wrapper: ReturnType<typeof mount>, lineId = 'SOURCE') {
  await wrapper.get('[aria-label="' + lineId + ' 按余量全收"]').trigger('click')
}
type Exposed = { resumeOrderSource(source: SupplierOrderSource, orderId?: string): Promise<boolean> }
const exposed = (wrapper: ReturnType<typeof mount>) => wrapper.vm as unknown as Exposed
const emittedSource = (wrapper: ReturnType<typeof mount>) => wrapper.emitted('create-order')![0]![0] as SupplierOrderSource

beforeEach(() => {
  vi.resetAllMocks(); can.mockReturnValue(true)
  unified.list.mockResolvedValue({ items: [], total: 0 })
  authState.currentUser = { id: 'warehouse', identity: { employment_epoch: 1, effective_context_key: 'original' } }
  authState.authorizationVersion = 1; authState.authzMode = 'enforce'
  route.query = {}
  api.workspace.mockResolvedValue(fixture()); api.receiptOptions.mockResolvedValue([])
})

describe('supplier-origin ordinary order entry', () => {
  it('requires one original note choice and sends unrelated papers as zero with WAIT', async () => {
    const data = fixture()
    data.shipments[0]!.lines = [
      sourceLine('TARGET', { source_type: 'FORMAL_ORDER', order_line_id: 'PAPER', quantity: '20', receivable_quantity: '10' }),
      sourceLine('OTHER', { quantity: '30', receivable_quantity: '30' }),
    ]
    api.workspace.mockResolvedValue(data)
    api.receive.mockResolvedValue(data.shipments[0])
    route.query = { shipment_ids: 'SHIPMENT,OTHER-SHIPMENT' }
    const wrapper = mount(Component, { ...options, attachTo: document.body, props: { ...options.props,
      receiptEntryPapers: { SHIPMENT: ['TARGET'], 'OTHER-SHIPMENT': ['OTHER-NOTE'] } } })
    try {
      await flushPromises()
      expect(wrapper.find('[aria-label="核实供应商实际送货"]').exists()).toBe(false)
      expect(wrapper.text()).toContain('有 2 张原送货单待选择')
      const chooser = wrapper.get('[aria-label="选择本次到货的原送货单"]')
      expect(chooser.findAll('button')).toHaveLength(2)
      await chooser.findAll('button')[0]!.trigger('click'); await flushPromises()
      expect(wrapper.text()).toContain('显示 1 张送货单')
      const form = wrapper.get('[aria-label="核实供应商实际送货"]')
      expect(form.find('[aria-label="未收余货处理"]').exists()).toBe(false)
      expect(form.get<HTMLInputElement>('[aria-label="TARGET 实收"]').element.value).toBe('')
      expect(document.activeElement).toBe(form.get('[aria-label="TARGET 实收"]').element)
      expect(form.get<HTMLInputElement>('[aria-label="OTHER 实收"]').element.value).toBe('')
      expect(form.get('[aria-label="OTHER 实收"]').isVisible()).toBe(false)
      await fillRemaining(wrapper, 'TARGET')
      form.findComponent({ name: 'CartonReceiptAllocations' }).vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 10 }])
      await form.trigger('submit'); await flushPromises()
      expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ remaining_action: 'WAIT',
        lines: [expect.objectContaining({ shipment_line_id: 'TARGET', received_quantity: 10 }),
          expect.objectContaining({ shipment_line_id: 'OTHER', received_quantity: 0, location_allocations: [] })] }))
    } finally { wrapper.unmount() }
  })

  it('offers the full note without prefilling another paper when the selected reservation is waiting on correction', async () => {
    const data = fixture()
    data.shipments[0]!.lines = [
      sourceLine('TARGET', { source_type: 'FORMAL_ORDER', order_line_id: 'PAPER', receivable_quantity: '0', reserved_quantity: '10' }),
      sourceLine('OTHER', { receivable_quantity: '5' }),
    ]
    api.workspace.mockResolvedValue(data)
    const wrapper = mount(Component, { ...options, props: { ...options.props, shipmentId: 'SHIPMENT', receiptEntryPapers: { SHIPMENT: ['TARGET'] } } })
    try {
      await flushPromises()
      const form = wrapper.get('[aria-label="核实供应商实际送货"]')
      expect(form.text()).toContain('所选纸品须等当前原单更正完成后再收料')
      await form.trigger('submit'); await flushPromises()
      expect(api.receive).not.toHaveBeenCalled()
      await form.findAll('button').find(button => button.text() === '查看整张送货单')!.trigger('click')
      expect(form.get<HTMLInputElement>('[aria-label="OTHER 实收"]').element.value).toBe('')
    } finally { wrapper.unmount() }
  })

  it('shows delivery notes while auxiliary data loads and opens a deferred deep link only after readiness', async () => {
    let finish!: (rows: Awaited<ReturnType<typeof cartonPositionsApi.locations>>) => void
    vi.mocked(cartonPositionsApi.locations).mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    const wrapper = mount(Component, options)
    try {
      await flushPromises()
      expect(wrapper.text()).toContain('DN-1')
      expect(wrapper.text()).toContain('正在读取收料所需的客户和仓位资料')
      expect(button(wrapper, '核实实际收到').attributes('disabled')).toBeDefined()
      await wrapper.setProps({ shipmentId: 'SHIPMENT' }); await flushPromises()
      expect(wrapper.find('[aria-label="核实供应商实际送货"]').exists()).toBe(false)
      finish([{ id: 'BIN', factory_id: 'huaxing', status: 'ACTIVE', warehouse: 'A', bin_code: '01' } as Awaited<ReturnType<typeof cartonPositionsApi.locations>>[number]])
      await flushPromises()
      expect(wrapper.find('[aria-label="核实供应商实际送货"]').exists()).toBe(true)
    } finally { wrapper.unmount() }
  })
  it('keeps displayed notes blocked when the main refresh fails even if auxiliary reads succeed', async () => {
    const wrapper = mount(Component, options)
    try {
      await flushPromises()
      api.workspace.mockRejectedValueOnce(new Error('送货单暂时无法核对'))
      await wrapper.findAll('button').find(row => row.text() === '刷新')!.trigger('click'); await flushPromises()
      expect(wrapper.text()).toContain('DN-1')
      expect(wrapper.text()).toContain('送货单暂时无法核对')
      expect(button(wrapper, '核实实际收到').attributes('disabled')).toBeDefined()
      expect(api.receive).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })
  it('keeps the main list visible and blocks acceptance when auxiliary data fails', async () => {
    vi.mocked(cartonPositionsApi.locations).mockRejectedValueOnce(new Error('仓位读取超时'))
    const wrapper = mount(Component, options)
    try {
      await flushPromises()
      expect(wrapper.text()).toContain('DN-1')
      expect(wrapper.text()).toContain('仓位读取超时')
      expect(button(wrapper, '核实实际收到').attributes('disabled')).toBeDefined()
      await wrapper.findAll('button').find(row => row.text() === '重试读取')!.trigger('click'); await flushPromises()
      expect(button(wrapper, '核实实际收到').attributes('disabled')).toBeUndefined()
    } finally { wrapper.unmount() }
  })
  it.each([
    { price: null, free: false, shown: '', hint: '原单未填写单价', action: 'PENDING' },
    { price: '0', free: false, shown: '0', hint: '原单单价为0，尚未确认免费，请转仓库核价', action: 'PENDING' },
    { price: '0', free: true, shown: '0', hint: '供应商已明确确认免费', action: 'FREE' },
  ])('shows and submits the actual ordinary original price: $hint', async ({ price, free, shown, hint, action }) => {
    const data = fixture(); data.shipments = [data.shipments[0]!]
    data.shipments[0]!.lines = [sourceLine('SOURCE', { source_type: 'FORMAL_ORDER', order_line_id: 'PAPER', quantity: '10', delivery_unit_price: price, free_confirmed: free })]
    api.workspace.mockResolvedValue(data); api.receive.mockResolvedValue({ ...data.shipments[0]!, status: 'RECEIVED' })
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    const input = wrapper.get<HTMLInputElement>('[aria-label="SOURCE 入库单价"]')
    expect(input.element.value).toBe(shown); expect(input.attributes('readonly')).toBeDefined(); expect(wrapper.text()).toContain(hint)
    await fillRemaining(wrapper)
    wrapper.findComponent({ name: 'CartonReceiptAllocations' }).vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 10 }])
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ lines: [expect.objectContaining({ unit_price: 0, price_action: action })] }))
    wrapper.unmount()
  })
  it('links an audited zero-arrival closed source without opening acceptance or restoring quantity', async () => {
    const data = fixture()
    data.shipments = [{ ...data.shipments[0]!, status: 'NOT_RECEIVED', lines: [sourceLine('SOURCE', {
      closed_source_linkable: true, received_quantity: '0', effective_quantity: '0', remaining_quantity: '0', closed_quantity: '836' })] }]
    api.workspace.mockResolvedValue(data)
    const wrapper = mount(Component, options); await flushPromises()
    await wrapper.findAll('button').find(row => row.attributes('aria-label') === '显示已处理送货单')!.trigger('click')
    expect(wrapper.text()).toContain('关联不恢复待收、不增加库存')
    await wrapper.get('[aria-label="SOURCE 关闭后关联客户"]').setValue('CUSTOMER')
    await wrapper.get('[aria-label="SOURCE 关闭后关联订单"]').setValue('PAPER')
    await wrapper.get('[aria-label="SOURCE 关闭后关联原因"]').setValue('核实原送货正式来源')
    const linked = { ...data.shipments[0]!, revision: 4, lines: [sourceLine('LINKED', { source_type: 'FORMAL_ORDER', order_line_id: 'PAPER',
      original_unmatched_line_id: 'SOURCE', remaining_quantity: '0', closed_quantity: '836', received_quantity: '0' })] }
    api.linkShipmentLine.mockResolvedValue(linked); api.workspace.mockResolvedValue({ ...data, shipments: [linked] })
    await wrapper.get('[aria-label="SOURCE 确认关闭后关联"]').trigger('click'); await flushPromises()
    expect(api.linkShipmentLine).toHaveBeenCalledWith('SHIPMENT', 'SOURCE', expect.objectContaining({ expected_revision: 3, order_line_id: 'PAPER', expected_order_revision: 2 }))
    expect(wrapper.text()).toContain('零到货关闭记录保留，请在原单逐行重开后核实到货')
    expect(api.receive).not.toHaveBeenCalled(); expect(api.changeNonArrival).not.toHaveBeenCalled()
    expect(wrapper.find('[aria-label="核实供应商实际送货"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('keeps the ordinary original card and bridges only its shortfall reopening controls', async () => {
    const data = fixture(), shipment = { ...data.shipments[0]!, status: 'NOT_RECEIVED', lines: [sourceLine('SOURCE', {
      source_type: 'FORMAL_ORDER', order_line_id: 'PAPER', closed_quantity: '2', remaining_quantity: '0', received_quantity: '0' })] }
    data.shipments = [shipment]; api.workspace.mockResolvedValue(data)
    unified.list.mockResolvedValue({ total: 1, items: [{ id: 'FORMAL:SHIPMENT', factory_id: 'huaxing', delivery_note_no: shipment.delivery_note_no,
      delivery_date: shipment.delivery_date, created_at: '', formal: shipment, special: [], lines: shipment.lines.map(line => ({ ...line, source_kind: 'FORMAL' })),
      receipts: [], status: 'NOT_RECEIVED', revision: 3, requires_correction: false, can_operate: true }] })
    const wrapper = mount(Component, { ...options, props: { factoryId: 'huaxing', shipmentId: 'FORMAL:SHIPMENT' },
      global: { stubs: { ...options.global.stubs, CartonUnifiedDeliveryNotes: true } } }); await flushPromises()
    expect(wrapper.find('[aria-label="送货单 DN-1 操作"]').exists()).toBe(true)
    expect(wrapper.getComponent({ name: 'CartonUnifiedDeliveryNotes' }).props()).toMatchObject({ reopenOnly: true, group: expect.objectContaining({ id: 'FORMAL:SHIPMENT' }) })
    expect(wrapper.text()).not.toContain('未找到当前权限内的原送货单')
    wrapper.getComponent({ name: 'CartonUnifiedDeliveryNotes' }).vm.$emit('changed'); await flushPromises()
    expect(api.workspace).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
  it.each(['FORMAL:SHIPMENT', 'CUD-ORIGINAL'])('keeps the restore result above history and locates the exact original note (%s)', async id => {
    const data = fixture()
    const shipment = { ...data.shipments[0]!, status: 'RECEIVED', lines: [sourceLine('SOURCE', {
      source_type: 'FORMAL_ORDER', order_line_id: 'PAPER', quantity: '100', received_quantity: '80',
      closed_quantity: '20', remaining_quantity: '0', receivable_quantity: '0',
    }), sourceLine('CARD', {
      source_type: 'FORMAL_ORDER', order_line_id: 'CARD-PAPER', unit: '张', received_quantity: '0',
      closed_quantity: '5', remaining_quantity: '0', receivable_quantity: '0',
    })] }
    const group = (formal: typeof shipment): UnifiedDelivery => ({
      id, factory_id: 'huaxing', delivery_note_no: formal.delivery_note_no, delivery_date: formal.delivery_date, created_at: '',
      formal, special: [], lines: formal.lines.map(line => ({ ...line, source_kind: 'FORMAL' })), receipts: [],
      status: formal.status, revision: formal.revision, requires_correction: false, can_operate: true,
    })
    const opened = { ...shipment, status: 'SENT', revision: 4, partially_received: true,
      lines: shipment.lines.map((line, index) => ({ ...line, closed_quantity: index ? '2' : '8',
        remaining_quantity: index ? '3' : '12', receivable_quantity: index ? '3' : '12' })) }
    const other = { ...data.shipments[1]!, delivery_note_no: 'DN-10' }
    api.workspace.mockResolvedValue({ ...data, shipments: [shipment, other] })
    unified.list.mockResolvedValue({ items: [group(shipment)], total: 1 })
    unified.reopenShortfall.mockImplementation(async () => {
      api.workspace.mockResolvedValue({ ...data, shipments: [opened, other] })
      unified.list.mockResolvedValue({ items: [group(opened)], total: 1 })
      return group(opened)
    })
    const wrapper = mount(Component, { ...options, attachTo: document.body, props: { ...options.props, search: 'DN-1' } })
    const action = (label: string) => wrapper.findAll('button').find(row => row.text() === label)!
    try {
      await flushPromises()
      const history = wrapper.get('[aria-label="显示已处理送货单"]')
      await history.trigger('click')
      await action('恢复原单待收').trigger('click')
      const form = wrapper.get('form[aria-label="重开短送余量"]')
      await form.get('[aria-label="SOURCE选择重开"]').setValue(true)
      await form.get('[aria-label="SOURCE重开数量"]').setValue('12')
      await form.get('[aria-label="CARD选择重开"]').setValue(true)
      await form.get('[aria-label="CARD重开数量"]').setValue('3')
      await form.get('[aria-label="重开短送原因"]').setValue('核对原单仍会补送')
      await form.trigger('submit'); await flushPromises()

      expect(history.attributes('aria-pressed')).toBe('true')
      expect(wrapper.text()).toContain('送货单 DN-1 已恢复 12 个、3 张为待收')
      expect(wrapper.find('[data-receiving-note-id]').exists()).toBe(false)
      expect(api.receive).not.toHaveBeenCalled()

      await action('查看这张待收单').trigger('click'); await flushPromises()
      expect(wrapper.get('[aria-label="显示待收货送货单"]').attributes('aria-pressed')).toBe('true')
      const original = wrapper.get('[data-receiving-note-id]')
      expect(original.attributes('data-receiving-note-id')).toBe(id === 'FORMAL:SHIPMENT' ? shipment.id : id)
      expect(document.activeElement).toBe(original.element)
      expect(original.text()).toContain('待收 12')
      expect(wrapper.text()).not.toContain('DN-10')
      expect(wrapper.find('[aria-label="统一送货验收"], [aria-label="核实供应商实际送货"]').exists()).toBe(false)
      await action('返回送货单列表').trigger('click'); await flushPromises()
      expect(wrapper.text()).toContain('DN-10')
    } finally { wrapper.unmount() }
  })
  it('hides closed-source association without complete zero-arrival evidence or current operation scope', async () => {
    const data = fixture(); data.shipments = [{ ...data.shipments[0]!, status: 'NOT_RECEIVED', lines: [sourceLine()] }]
    api.workspace.mockResolvedValue(data)
    const wrapper = mount(Component, options); await flushPromises()
    await wrapper.findAll('button').find(row => row.attributes('aria-label') === '显示已处理送货单')!.trigger('click')
    expect(wrapper.find('[aria-label="SOURCE 关闭后关联客户"]').exists()).toBe(false)
    data.shipments[0]!.lines[0]!.closed_source_linkable = true; data.shipments[0]!.can_operate = false
    await wrapper.findAll('button').find(row => row.text() === '刷新')!.trigger('click'); await flushPromises()
    expect(wrapper.find('[aria-label="SOURCE 关闭后关联客户"]').exists()).toBe(false)
    wrapper.unmount()
  })
  it('resolves legacy FORMAL references and grouped child IDs to their exact original note', async () => {
    const plain = mount(Component, { ...options, props: { factoryId: 'huaxing', shipmentId: 'FORMAL:SHIPMENT' } })
    await flushPromises()
    expect(plain.find('[role="dialog"]').exists()).toBe(true)
    expect(plain.text()).not.toContain('未找到当前权限内的原送货单')
    plain.unmount()
    const workspace = fixture(), shipment = workspace.shipments[0]!
    unified.list.mockResolvedValue({ total: 1, items: [{ id: 'CUD-ORIGINAL', factory_id: 'huaxing', delivery_note_no: shipment.delivery_note_no,
      delivery_date: shipment.delivery_date, created_at: '', formal: shipment, special: [], lines: shipment.lines.map(line => ({ ...line, source_kind: 'FORMAL' })),
      receipts: [], status: 'SENT', revision: 3, requires_correction: false, can_operate: true }] })
    const grouped = mount(Component, { props: { factoryId: 'huaxing', shipmentId: 'SHIPMENT' }, global: { stubs: { CartonUnifiedDeliveryNotes: true } } })
    await flushPromises()
    const card = grouped.getComponent({ name: 'CartonUnifiedDeliveryNotes' })
    expect(card.props()).toMatchObject({ group: expect.objectContaining({ id: 'CUD-ORIGINAL' }), autoOpen: true })
    expect(grouped.text()).not.toContain('未找到当前权限内的原送货单')
    await grouped.findAll('button').find(button => button.text() === '查看全部送货单')!.trigger('click')
    expect(grouped.emitted('clear-focus')).toHaveLength(1)
    grouped.unmount()
  })
  it('counts only the other posted receipt, net of damage, and separates units', () => {
    const shipment = fixture().shipments[0]!
    shipment.lines = [sourceLine('SOURCE')]
    const row = { shipment_line_id: 'SOURCE', received_quantity: 5, damaged_quantity: 1,
      rejected_quantity: 0, unusable_quantity: 0, difference_reason: '破损' }
    const batch = { receipt_id: 'FIRST', status: 'POSTED', acceptance_date: '2026-12-14', confirmed_at: '', lines: [row] }
    shipment.acceptance_history = [batch, { ...batch, receipt_id: 'REVERSED', status: 'REVERSED' },
      { ...batch, receipt_id: 'SECOND', lines: [{ ...row, received_quantity: 2, damaged_quantity: 0 }] }]
    expect(retainedReceipts(shipment, 'SECOND')).toBe('4 个')
    expect(retainedReceipts(shipment, 'FIRST')).toBe('2 个')
    expect(retainedReceipts(shipment, 'UNKNOWN')).toBe('')
    expect(receiptTotal([{ effective_quantity: '2.5000', unit: '个' }, { effective_quantity: '0.25', unit: '张' }])).toBe('2.5 个、0.25 张')
    batch.lines = []
    expect(retainedReceipts(shipment, 'SECOND')).toBe('')
  })
  it('previews all entries for the same purchase line once and withholds ambiguous balances', () => {
    const orders = fixture().orders
    const source = { order_line_id: 'PAPER', unit: '个' }
    const entries = [{ source, inbound: 40000n }, { source, inbound: 20000n }]
    expect(purchasePending(orders, entries).get('PAPER')).toBe('1994 个')
    orders[0]!.awaiting_issue = true
    expect(purchasePending(orders, entries).has('PAPER')).toBe(false)
  })
  it('continues the original delivery using only its remaining quantity and preserves the chosen remainder action', async () => {
    const data = fixture()
    Object.assign(data.orders[0]!.lines[0]!, { required_quantity: '110', received_quantity: '60', remaining_to_ship: '10' })
    data.shipments = [{ ...data.shipments[0]!, receipt_id: 'FIRST', receipt_status: 'POSTED', partially_received: true,
      lines: [sourceLine('SOURCE', { source_type: 'FORMAL_ORDER', order_line_id: 'PAPER', quantity: '100',
        received_quantity: '60', remaining_quantity: '40', receivable_quantity: '40' })],
      acceptance_history: [{ receipt_id: 'FIRST', status: 'POSTED', acceptance_date: '2026-09-30', confirmed_at: '', lines: [] }] }]
    api.workspace.mockResolvedValue(data)
    api.receive.mockResolvedValue({ ...data.shipments[0]!, status: 'RECEIVED' })
    const wrapper = mount(Component, options); await flushPromises()
    expect(wrapper.text()).toContain('累计到货 60 · 待收 40')
    expect(button(wrapper, '关联已入库记录')).toBeUndefined()
    await button(wrapper, '继续收余货').trigger('click'); await flushPromises()
    expect(wrapper.get<HTMLInputElement>('[aria-label="SOURCE 实收"]').element.value).toBe('')
    expect(wrapper.get('form').text()).toContain('收货前本单待收 40 个')
    expect(wrapper.get('[aria-label="SOURCE 实收"]').attributes('max')).toBe('40')
    expect(wrapper.get<HTMLSelectElement>('[aria-label="未收余货处理"]').element.value).toBe('WAIT')
    await wrapper.get('[aria-label="短送结案选项"]').trigger('click')
    await wrapper.get('[aria-label="未收余货处理"]').setValue('CLOSE')
    await wrapper.get('[aria-label="SOURCE 实收"]').setValue(30)
    expect(wrapper.get('[aria-label="短送结案原因"]').attributes('required')).toBeUndefined()
    expect(wrapper.get('[aria-label="本批验收汇总"]').findAll('dd').map(item => item.text())).toEqual(['30 个', '0 个', '20 个', '10 个'])
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(api.receive).not.toHaveBeenCalled()
    await wrapper.get('[aria-label="未收余货处理"]').setValue('WAIT')
    expect(wrapper.find('[aria-label="短送结案原因"]').exists()).toBe(false)
    expect(wrapper.get('[aria-label="本批验收汇总"]').findAll('dd').map(item => item.text())).toEqual(['30 个', '10 个', '20 个'])
    expect(wrapper.get('form').text()).toContain('请选择入库仓位')
    expect(wrapper.get('form button[type="submit"]').attributes('disabled')).toBeDefined()
    await fillRemaining(wrapper)
    wrapper.findComponent({ name: 'CartonReceiptAllocations' }).vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 40 }])
    await wrapper.get('[aria-label="发货验收日期"]').setValue('2026-10-01')
    await wrapper.get('form').trigger('submit'); await flushPromises()
    expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ remaining_action: 'WAIT', acceptance_date: '2026-10-01',
      lines: [expect.objectContaining({ received_quantity: 40 })] }))
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    await wrapper.findAll('button').find(row => row.text() === '冲销本次收料')!.trigger('click')
    expect(wrapper.emitted('reverse')?.[0]).toEqual(['FIRST'])
    wrapper.unmount()
  })
  it('records a reasoned shortfall for one paper of a focused legacy note and leaves the others waiting', async () => {
    const data = fixture()
    data.shipments = [{ ...data.shipments[0]!, lines: [
      sourceLine('TARGET', { source_type: 'FORMAL_ORDER', order_line_id: 'PAPER', receivable_quantity: '60' }),
      sourceLine('OTHER', { receivable_quantity: '30' }),
    ] }]
    api.workspace.mockResolvedValue(data)
    api.receive.mockResolvedValue(data.shipments[0])
    const wrapper = mount(Component, { ...options, props: { ...options.props, shipmentId: 'SHIPMENT',
      receiptEntryPapers: { SHIPMENT: ['TARGET'] } } })
    try {
      await flushPromises()
      const form = wrapper.get('form[aria-label="核实供应商实际送货"]')
      await form.get('[aria-label="短送结案选项"]').trigger('click')
      await form.get('[aria-label="TARGET 关闭此纸品余量"]').setValue(true)
      await form.get('[aria-label="短送结案原因"]').setValue('供应商确认不再补送')
      await form.trigger('submit')
      expect(api.receive).not.toHaveBeenCalled()
      expect(form.text()).toContain('请填写结案纸品的本批实到数量')
      await form.get('[aria-label="TARGET 实收"]').setValue(0)
      await form.trigger('submit'); await flushPromises()
      expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ remaining_action: 'WAIT', lines: [
        expect.objectContaining({ shipment_line_id: 'TARGET', received_quantity: 0, close_remaining: true, difference_reason: '供应商确认不再补送', location_allocations: [] }),
        expect.objectContaining({ shipment_line_id: 'OTHER', received_quantity: 0, difference_reason: '', location_allocations: [] }),
      ] }))
      expect(api.receive.mock.calls[0]![1].lines[1].close_remaining).toBeUndefined()
    } finally { wrapper.unmount() }
  })
  it('groups only this note and contract/item/PO without creating orders or inferring product quantities', async () => {
    const wrapper = mount(Component, options); await flushPromises()
    expect(wrapper.find('[aria-label="SOURCE 待核补建正式订单"]').exists()).toBe(false)
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    const sourceToggle = wrapper.get('[aria-label="SOURCE 展开或收起已有订单关联"]')
    expect(sourceToggle.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('#order-source-SOURCE').isVisible()).toBe(false)
    await sourceToggle.trigger('click')
    expect(sourceToggle.attributes('aria-expanded')).toBe('true')
    await wrapper.get('[aria-label="SOURCE 验收关联原因"]').setValue('保留已填关联依据')
    await sourceToggle.trigger('click')
    expect(wrapper.get('#order-source-SOURCE').isVisible()).toBe(false)
    await sourceToggle.trigger('click')
    expect(wrapper.get<HTMLInputElement>('[aria-label="SOURCE 验收关联原因"]').element.value).toBe('保留已填关联依据')
    await wrapper.get('[aria-label="SOURCE 补建正式订单"]').trigger('click')
    const source = emittedSource(wrapper)
    expect(source).toMatchObject({ factoryId: 'huaxing', shipmentId: 'SHIPMENT', sourceLineId: 'SOURCE', deliveryNoteNo: 'DN-1', contractNo: 'CONTRACT', itemNo: 'ITEM', customerPo: 'PO', supplierId: '' })
    expect(source.customerCode).toBeUndefined()
    expect(source.papers.map(line => line.id)).toEqual(['SOURCE', 'PARTITION'])
    expect(source.papers.map(line => line.quantity)).toEqual(['836', '1600'])
    expect(isSupplierOrderSource(source)).toBe(true)
    expect(api.linkShipmentLine).not.toHaveBeenCalled(); expect(api.receive).not.toHaveBeenCalled()
    source.papers[0]!.quantity = '123'
    expect(wrapper.text()).toContain('发货 836 个')
    wrapper.unmount()
  })

  it.each(['carton_procurement:read', 'carton_procurement:receipt_write', 'carton_procurement:inventory_write', 'carton_procurement:order_write'])('requires %s before offering source creation', async permission => {
    can.mockImplementation(value => value !== permission)
    const wrapper = mount(Component, options); await flushPromises()
    expect(wrapper.find('[aria-label="SOURCE 待核补建正式订单"]').exists()).toBe(false)
    expect(wrapper.emitted('create-order')).toBeUndefined()
    wrapper.unmount()
  })

  it('does not offer creation for a shipment outside current customer operation scope', async () => {
    const data = fixture(); data.shipments[0]!.can_operate = false; api.workspace.mockResolvedValue(data)
    const wrapper = mount(Component, options); await flushPromises()
    expect(wrapper.find('[aria-label="SOURCE 待核补建正式订单"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('places receipt association and actual acceptance in one right-side action group', async () => {
    const wrapper = mount(Component, options); await flushPromises()
    const actions = wrapper.get('[aria-label="送货单 DN-1 操作"]')
    expect(actions.findAll('button').map(row => row.text())).toEqual(['关联已入库记录', '核实实际收到'])
    wrapper.unmount()
  })

  it('restores the entire receipt draft on return and only preselects a unique paper after locking', async () => {
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    await dialog.get('[aria-label="SOURCE 实收"]').setValue(800)
    await dialog.get('[aria-label="SOURCE 差异原因"]').setValue('核对实物短收')
    await dialog.get('[aria-label="发货验收日期"]').setValue('2026-10-13')
    const allocations = wrapper.findAllComponents({ name: 'CartonReceiptAllocations' })
    allocations[0]!.vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 800 }]); await flushPromises()
    await dialog.get('[aria-label="SOURCE 补建正式订单"]').trigger('click')
    const source = emittedSource(wrapper)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(await exposed(wrapper).resumeOrderSource(source)).toBe(true); await flushPromises()
    expect(wrapper.get('[aria-label="SOURCE 实收"]').element).toHaveProperty('value', '800')
    expect(wrapper.get('[aria-label="SOURCE 差异原因"]').element).toHaveProperty('value', '核对实物短收')
    expect(wrapper.get('[aria-label="发货验收日期"]').element).toHaveProperty('value', '2026-10-13')
    expect(wrapper.findAllComponents({ name: 'CartonReceiptAllocations' })[0]!.props('modelValue')).toEqual([{ location_id: 'BIN', quantity: 800 }])
    await wrapper.get('[role="dialog"]').get('[aria-label="SOURCE 补建正式订单"]').trigger('click')
    expect(await exposed(wrapper).resumeOrderSource(source, 'ORDER')).toBe(true); await flushPromises()
    expect(wrapper.get('[aria-label="SOURCE 验收关联订单"]').element).toHaveProperty('value', 'PAPER')
    expect(wrapper.get('[aria-label="PARTITION 验收关联订单"]').element).toHaveProperty('value', '')
    expect(api.linkShipmentLine).not.toHaveBeenCalled(); expect(api.receive).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('never copies a paused receipt into another note or factory and discards it on identity change', async () => {
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="SOURCE 实收"]').setValue(700)
    await wrapper.get('[role="dialog"]').get('[aria-label="SOURCE 补建正式订单"]').trigger('click')
    const source = emittedSource(wrapper)
    expect(await exposed(wrapper).resumeOrderSource({ ...source, factoryId: 'huakang-a' })).toBe(false)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(await exposed(wrapper).resumeOrderSource({ ...source, sourceLineId: 'PARTITION' })).toBe(false)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(await exposed(wrapper).resumeOrderSource({ ...source, shipmentId: 'OTHER-SHIPMENT', sourceLineId: 'OTHER-NOTE', papers: [sourceLine('OTHER-NOTE')] })).toBe(true)
    expect(wrapper.get('[aria-label="OTHER-NOTE 实收"]').element).toHaveProperty('value', '')
    await wrapper.get('[aria-label="OTHER-NOTE 实收"]').setValue(123)
    await wrapper.get('[role="dialog"]').get('[aria-label="OTHER-NOTE 补建正式订单"]').trigger('click')
    const otherSource = wrapper.emitted('create-order')![1]![0] as SupplierOrderSource
    authState.currentUser = { id: 'new-operator', identity: { employment_epoch: 1, effective_context_key: 'new' } }; await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(await exposed(wrapper).resumeOrderSource(otherSource)).toBe(true); await flushPromises()
    expect(wrapper.get('[aria-label="OTHER-NOTE 实收"]').element).toHaveProperty('value', '')
    wrapper.unmount()
  })

  it('keeps unresolved source and acceptance drafts when workspace refresh fails', async () => {
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="SOURCE 实收"]').setValue(700)
    await wrapper.get('[role="dialog"]').get('[aria-label="SOURCE 补建正式订单"]').trigger('click')
    const source = emittedSource(wrapper); api.workspace.mockRejectedValueOnce(new Error('暂时读取失败'))
    expect(await exposed(wrapper).resumeOrderSource(source, 'ORDER')).toBe(false); await flushPromises()
    expect(wrapper.text()).toContain('暂时读取失败')
    expect(await exposed(wrapper).resumeOrderSource(source)).toBe(true); await flushPromises()
    expect(wrapper.get('[aria-label="SOURCE 实收"]').element).toHaveProperty('value', '700')
    wrapper.unmount()
  })

  it('does not guess a paper when the newly locked order has duplicate compatible lines', async () => {
    const data = fixture()
    data.orders[0]!.lines.push({ ...data.orders[0]!.lines[0]!, id: 'DUPLICATE', child_no: 'CT-ORDER/02', line_no: 2 })
    api.workspace.mockResolvedValue(data)
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="SOURCE 补建正式订单"]').trigger('click')
    const source = emittedSource(wrapper)
    expect(await exposed(wrapper).resumeOrderSource(source, 'ORDER')).toBe(true); await flushPromises()
    const target = wrapper.get<HTMLSelectElement>('[aria-label="SOURCE 验收关联订单"]')
    expect(target.findAll('option').map(row => row.attributes('value'))).toEqual(['', 'PAPER', 'DUPLICATE'])
    expect(target.element.value).toBe('')
    expect(api.linkShipmentLine).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('does not report restoration success for an unissued, unavailable or unrelated created order', async () => {
    const data = fixture(); api.workspace.mockResolvedValue(data)
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    await wrapper.get('[aria-label="SOURCE 补建正式订单"]').trigger('click')
    const source = emittedSource(wrapper)
    expect(await exposed(wrapper).resumeOrderSource(source, 'NOT-VISIBLE')).toBe(false)
    data.orders[0]!.awaiting_issue = true
    expect(await exposed(wrapper).resumeOrderSource(source, 'ORDER')).toBe(false)
    data.orders[0]!.awaiting_issue = false; data.orders[0]!.item_no = 'ANOTHER-ITEM'
    expect(await exposed(wrapper).resumeOrderSource(source, 'ORDER')).toBe(false)
    expect(api.linkShipmentLine).not.toHaveBeenCalled()
    expect(wrapper.emitted('create-order')).toHaveLength(1)
    expect(await exposed(wrapper).resumeOrderSource(source)).toBe(true)
    wrapper.unmount()
  })

  it('links only the selected original row and restores quantities, bins and price across changed line IDs and ordering', async () => {
    const data = fixture(); data.shipments[0]!.lines = [sourceLine(), sourceLine('SECOND')]; api.workspace.mockResolvedValue(data)
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    await dialog.get('[aria-label="SOURCE 实收"]').setValue(800)
    await dialog.get('[aria-label="SECOND 实收"]').setValue(600)
    await dialog.get('[aria-label="SOURCE 差异原因"]').setValue('纸箱短收核实')
    await dialog.get('[aria-label="SOURCE 破损"]').setValue(2)
    await dialog.get('[aria-label="SOURCE 拒收"]').setValue(3)
    await dialog.get('[aria-label="SOURCE 其他不可用"]').setValue(4)
    wrapper.findAllComponents({ name: 'CartonReceiptAllocations' })[0]!.vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 791 }])
    await dialog.get('[aria-label="SOURCE 验收关联客户"]').setValue('CUSTOMER')
    await dialog.get('[aria-label="SOURCE 验收关联订单"]').setValue('PAPER')
    await dialog.get('[aria-label="SOURCE 验收关联原因"]').setValue('核对补建正式订单')
    const linked = { ...data.shipments[0]!, revision: 4, lines: [sourceLine('SECOND'), { ...sourceLine('SERVER-NEW-ID'), source_type: 'FORMAL_ORDER' as const,
      original_unmatched_line_id: 'SOURCE', order_line_id: 'PAPER', packaging_type: '外箱', child_no: 'CT-ORDER/01' }] }
    api.linkShipmentLine.mockResolvedValue(linked); api.workspace.mockResolvedValue({ ...data, shipments: [linked] })
    await dialog.get('[aria-label="SOURCE 验收确认关联"]').trigger('click'); await flushPromises()
    expect(api.linkShipmentLine).toHaveBeenCalledTimes(1)
    expect(api.linkShipmentLine).toHaveBeenCalledWith('SHIPMENT', 'SOURCE', expect.objectContaining({ order_line_id: 'PAPER', expected_revision: 3, expected_order_revision: 2 }))
    expect(wrapper.get('[aria-label="SERVER-NEW-ID 实收"]').element).toHaveProperty('value', '800')
    expect(wrapper.get('[aria-label="SECOND 实收"]').element).toHaveProperty('value', '600')
    expect(wrapper.get('[aria-label="SERVER-NEW-ID 差异原因"]').element).toHaveProperty('value', '纸箱短收核实')
    expect(wrapper.findAllComponents({ name: 'CartonReceiptAllocations' })[1]!.props('modelValue')).toEqual([{ location_id: 'BIN', quantity: 791 }])
    expect(wrapper.get('[aria-label="SERVER-NEW-ID 入库单价"]').element).toHaveProperty('value', '3.22')
    expect(wrapper.get('[aria-label="SERVER-NEW-ID 破损"]').element).toHaveProperty('value', '2')
    expect(wrapper.get('[aria-label="SERVER-NEW-ID 拒收"]').element).toHaveProperty('value', '3')
    expect(wrapper.get('[aria-label="SERVER-NEW-ID 其他不可用"]').element).toHaveProperty('value', '4')
    expect(api.receive).not.toHaveBeenCalled()
    expect(api.receiptOptions).toHaveBeenCalledTimes(2)
    const restored = wrapper.get('[role="dialog"]')
    await restored.findAll('article')[0]!.findAll('button').find(row => row.text() === '此项未到')!.trigger('click')
    api.receive.mockResolvedValue({ ...linked, receipt_id: 'RECEIPT' })
    await restored.trigger('submit'); await flushPromises()
    expect(api.receive).toHaveBeenCalledTimes(1)
    expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ expected_revision: 4,
      lines: [expect.objectContaining({ shipment_line_id: 'SECOND', received_quantity: 0 }),
        expect.objectContaining({ shipment_line_id: 'SERVER-NEW-ID', received_quantity: 800, unit_price: 3.22, damaged_quantity: 2, rejected_quantity: 3, unusable_quantity: 4,
          no_order_decision: '', requested_by: '', customer_code: '', location_allocations: [{ location_id: 'BIN', quantity: 791 }] })] }))
    wrapper.unmount()
  })

  it('retains the acceptance dialog and all fields after an association rejection', async () => {
    const wrapper = mount(Component, options); await flushPromises()
    await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
    const dialog = wrapper.get('[role="dialog"]')
    await dialog.get('[aria-label="SOURCE 实收"]').setValue(700)
    await dialog.get('[aria-label="SOURCE 验收关联客户"]').setValue('CUSTOMER')
    await dialog.get('[aria-label="SOURCE 验收关联订单"]').setValue('PAPER')
    await dialog.get('[aria-label="SOURCE 验收关联原因"]').setValue('核对补建正式订单')
    api.linkShipmentLine.mockRejectedValue(new Error('本次送货数量超过正式订单需求'))
    await dialog.get('[aria-label="SOURCE 验收确认关联"]').trigger('click'); await flushPromises()
    expect(wrapper.get('[aria-label="SOURCE 实收"]').element).toHaveProperty('value', '700')
    expect(wrapper.get('[aria-label="SOURCE 验收关联订单"]').element).toHaveProperty('value', 'PAPER')
    expect(wrapper.text()).toContain('本次送货数量超过正式订单需求')
    expect(api.receive).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})

describe('supplier-origin material and draft guards', () => {
  it('accepts the approved one-way outer-carton alias while excluding real type and dimension-unit conflicts', () => {
    const source = sourceLine(), paper = fixture().orders[0]!.lines[0]!
    expect(supplierPaperCompatible(source, paper)).toBe(true)
    expect(supplierPaperCompatible({ ...source, packaging_type: '外箱' }, { ...paper, packaging_type: '普通箱' })).toBe(false)
    expect(supplierPaperCompatible(source, { ...paper, packaging_type: '内箱' })).toBe(false)
    expect(supplierPaperCompatible(source, { ...paper, dimension_unit: 'cm' })).toBe(false)
    expect(supplierPaperCompatible({ ...source, dimension_unit: 'cm' }, paper)).toBe(false)
    expect(supplierPaperCompatible({ ...source, specification: '19.875*11.25*15.375' }, { ...paper, dimension_unit: 'cm' })).toBe(true)
    expect(supplierPaperCompatible({ ...source, packaging_type: '隔板', unit: '个', specification: '10*20cm' }, { ...paper, packaging_type: '隔板', unit: '张', dimension_unit: 'cm', specification: '10*20' })).toBe(true)
  })

  it('requires intact bounded source identity and prevents draft papers from mixing another order or source', () => {
    const source: SupplierOrderSource = { factoryId: 'huaxing', shipmentId: 'S', sourceLineId: 'SOURCE', deliveryNoteNo: 'DN', supplierId: '', contractNo: 'CONTRACT', itemNo: 'ITEM', customerPo: 'PO', papers: [sourceLine()] }
    expect(isSupplierOrderSource({ ...source, createdOrderNo: 'CT-SAVED' })).toBe(true)
    expect(isSupplierOrderSource({ ...source, createdOrderNo: 3 })).toBe(false)
    expect(isSupplierOrderSource({ ...source, sourceLineId: 'MISSING' })).toBe(false)
    expect(isSupplierOrderSource({ ...source, papers: [sourceLine('SOURCE', { contract_no: 'OTHER' })] })).toBe(false)
    expect(isSupplierOrderSource({ ...source, papers: [sourceLine('SOURCE', { order_line_id: 'PAPER' })] })).toBe(false)
    expect(isSupplierOrderSource({ ...source, papers: [sourceLine('SOURCE', { quantity: 'NaN' })] })).toBe(false)
  })
})

it('requires explicit classification for unknown deliveries and preserves full rejection', async () => {
  const data = fixture(); data.shipments = [data.shipments[0]!]; data.shipments[0]!.lines = [sourceLine('SOURCE', { contract_no: '', item_no: '', customer_name: '' })]
  api.workspace.mockResolvedValue(data)
  api.receive.mockResolvedValue({ ...data.shipments[0]!, receipt_id: 'RECEIPT' })
  const wrapper = mount(Component, options); await flushPromises()
  await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
  const dialog = wrapper.get('[role="dialog"]')
  expect(dialog.get('[aria-label="SOURCE 无单处理结论"]').findAll('option').map(row => row.attributes('value'))).toEqual(['', 'SAMPLE', 'MISC', 'GIFT', 'WRONG_DELIVERY'])
  expect(dialog.find('[aria-label="SOURCE 样板箱客户"]').exists()).toBe(false)
  await fillRemaining(wrapper)
  await dialog.trigger('submit'); await flushPromises()
  expect(api.receive).not.toHaveBeenCalled(); expect(wrapper.text()).toContain('正单请先补建或关联订单')
  await dialog.get('[aria-label="SOURCE 无单处理结论"]').setValue('WRONG_DELIVERY')
  await dialog.get('[aria-label="SOURCE 差异原因"]').setValue('送错物料全数拒收')
  await dialog.trigger('submit'); await flushPromises()
  expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ lines: [expect.objectContaining({ no_order_decision: 'WRONG_DELIVERY', received_quantity: 836, rejected_quantity: 836, location_allocations: [] })] }))
  expect(api.linkShipmentLine).not.toHaveBeenCalled(); wrapper.unmount()
})

it.each(['SAMPLE', 'MISC', 'GIFT'] as const)('receives explicitly classified %s along the original note without creating an order', async kind => {
  const data = fixture(); data.shipments = [data.shipments[0]!]
  data.shipments[0]!.lines = [sourceLine('SOURCE', { quantity: '10', delivery_unit_price: kind === 'GIFT' ? '0' : '3.22', free_confirmed: kind === 'GIFT' })]
  api.workspace.mockResolvedValue(data); api.receive.mockResolvedValue({ ...data.shipments[0]!, status: 'RECEIVED', receipt_id: 'RC' })
  unified.list.mockResolvedValue({ items: [], options: { workshops: [{ id: 'WORKSHOP', name: '本厂车间' }] } })
  const wrapper = mount(Component, options); await flushPromises()
  await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
  expect(wrapper.find('[aria-label="SOURCE 价格核对"]').exists()).toBe(false)
  expect(wrapper.get('[aria-label="SOURCE 入库单价"]').attributes('readonly')).toBeDefined()
  await fillRemaining(wrapper)
  await wrapper.get('[aria-label="SOURCE 无单处理结论"]').setValue(kind)
  expect(wrapper.find('[aria-label="SOURCE 入库客户"]').exists()).toBe(false)
  wrapper.findComponent({ name: 'CartonReceiptAllocations' }).vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 10 }])
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ lines: [expect.objectContaining({ no_order_decision: kind,
    received_quantity: 10, unit_price: kind === 'GIFT' ? 0 : 3.22, price_action: kind === 'GIFT' ? 'FREE' : 'MATCH' })] }))
  expect(wrapper.emitted('create-order')).toBeUndefined(); expect(api.linkShipmentLine).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('reopens only the original legacy sample classification for a verified reversed shipment batch', async () => {
  const data = fixture(); data.shipments = [data.shipments[0]!]
  const shipment = data.shipments[0]!
  shipment.lines = [sourceLine('SOURCE', { quantity: '10', receivable_quantity: '10', delivery_unit_price: '0', free_confirmed: true })]
  shipment.requires_correction = true; shipment.receipt_id = 'REVERSED-RECEIPT'; shipment.receipt_status = 'REVERSED'
  shipment.legacy_correction_lines = [{ shipment_line_id: 'SOURCE', received_quantity: 10, damaged_quantity: 0, rejected_quantity: 0, unusable_quantity: 0,
    no_order_decision: 'SAMPLE', customer_code: 'CUSTOMER', requested_by: '原需求人', sample_purpose: '原样板确认', unit: '个', unit_price: 0, zero_price_kind: 'FREE',
    paper_quality: 'A=B', specification: '19.875X11.25X15.375inch', dimension_unit: 'in', location_allocations: [], difference_reason: '' }]
  api.workspace.mockResolvedValue(data); api.receive.mockResolvedValue({ ...shipment, status: 'RECEIVED' })
  const wrapper = mount(Component, options); await flushPromises()
  await button(wrapper, '更正原单验收').trigger('click'); await flushPromises()
  expect(wrapper.get('[aria-label="SOURCE 无单处理结论"]').findAll('option').map(row => row.attributes('value'))).toEqual(['', 'SAMPLE', 'WRONG_DELIVERY'])
  expect(wrapper.get<HTMLSelectElement>('[aria-label="SOURCE 无单处理结论"]').element.value).toBe('SAMPLE')
  expect(wrapper.text()).toContain('原需求人')
  await fillRemaining(wrapper)
  await wrapper.get('[aria-label="送货单验收更正原因"]').setValue('核对原样板实际数量')
  wrapper.findComponent({ name: 'CartonReceiptAllocations' }).vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 10 }])
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ lines: [expect.objectContaining({ no_order_decision: 'SAMPLE', customer_code: 'CUSTOMER', requested_by: '原需求人', unit_price: 0, zero_price_kind: 'FREE' })] }))
  wrapper.unmount()
})

it('shows and submits the supplier price on legacy unmatched notes without a new price field', async () => {
  const data = fixture(); data.shipments = [data.shipments[0]!]
  const source = sourceLine('SOURCE', { quantity: '10', unit_price: '1.69' })
  delete source.delivery_unit_price
  data.shipments[0]!.lines = [source]
  api.workspace.mockResolvedValue(data)
  api.receive.mockResolvedValue({ ...data.shipments[0]!, status: 'RECEIVED', receipt_id: 'RC' })
  const wrapper = mount(Component, options); await flushPromises()
  await button(wrapper, '核实实际收到').trigger('click'); await flushPromises()
  expect(wrapper.get<HTMLInputElement>('[aria-label="SOURCE 入库单价"]').element.value).toBe('1.69')
  await fillRemaining(wrapper)
  await wrapper.get('[aria-label="SOURCE 无单处理结论"]').setValue('GIFT')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.receive).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('供应商原单有收费价格')
  await wrapper.get('[aria-label="SOURCE 无单处理结论"]').setValue('SAMPLE')
  wrapper.findComponent({ name: 'CartonReceiptAllocations' }).vm.$emit('update:modelValue', [{ location_id: 'BIN', quantity: 10 }])
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(api.receive).toHaveBeenCalledWith('SHIPMENT', expect.objectContaining({ lines: [expect.objectContaining({ unit_price: 1.69, price_action: 'MATCH' })] }))
  wrapper.unmount()
})
