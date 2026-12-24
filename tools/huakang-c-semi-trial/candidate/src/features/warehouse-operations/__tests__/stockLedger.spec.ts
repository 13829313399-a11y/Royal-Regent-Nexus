import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'
import { CalendarDate } from '@internationalized/date'
import StockLedger from '../WarehouseStockLedger.vue'
import { inventorySearchKey } from '../inventorySearch'
import { sortStockRows } from '../stockLedger'
import type { WarehouseBatch } from '@/api/warehouseOperations'

const batch = (id: string, values: Partial<WarehouseBatch> = {}): WarehouseBatch => ({
  id, item_code: id, item_name: '布料' + id, unit: '码', process_state: '', material_category: 'FABRIC',
  warehouse_name: 'A', location: 'A1', location_id: 'A1', location_label: 'A / A1', location_verified: true, location_status: 'ACTIVE',
  lot: 'LOT-1', roll_no: 'R1', quantity: '0.1', available_quantity: '0.1', quality_status: 'PENDING_INSPECTION',
  received_on: '2026-10-01', source_no: 'DN-' + id, source_document: 'RECEIPT-' + id, counterparty: '纺织厂', production_no: 'PO-1', ...values,
})
let wrapper: VueWrapper | undefined
const search = ref('')
function open(rows: WarehouseBatch[], canOperate = true) {
  search.value = ''
  wrapper = mount(StockLedger, { attachTo: document.body, props: { rows, warehouse: 'fabric', canOperate, loading: false }, global: {
    provide: { [inventorySearchKey as symbol]: { search, submitted: ref(0), active: ref(true) } },
    stubs: { RouterLink: { template: '<a><slot /></a>' }, DateRangeFilter: { name: 'DateRangeFilter', props: ['modelValue'], emits: ['update:modelValue'], template: '<button>日期</button>' } },
  } })
  return wrapper
}
afterEach(() => { wrapper?.unmount(); wrapper = undefined })

describe('fabric stock queries and selection', () => {
  it('separates net outbound and rework in the row and batch details', async () => {
    const view = open([batch('RW', { outbound_quantity:'2', rework_quantity:'3' })])
    const row = view.get('tbody tr')
    expect(row.text()).toContain('出 2')
    expect(row.text()).toContain('委外退厂返工 3 码')
    await row.findAll('button').find(b => b.text() === '详情')!.trigger('click')
    await flushPromises()
    expect(new DOMWrapper(document.body).get('[role=dialog]').text()).toContain('委外退厂返工3 码')
  })
  it('keeps semi-finished stock filters and their reset action outside the fabric layout', async () => {
    const view = open([batch('A', { quality_status: 'HOLD' })])
    expect(view.findAll('thead th').map(cell => cell.text())).toContain('物料名称 / 编码')
    await view.setProps({ warehouse: 'semi' })
    const bar = view.get('.stock-filters')
    expect(bar.classes()).not.toContain('fabric-filter-grid')
    expect(bar.get<HTMLSelectElement>('[aria-label=库存状态]').element.value).toBe('IN_STOCK')
    expect(bar.find('.fabric-filter-clear').exists()).toBe(false)
    await bar.get('[aria-label=库存状态]').setValue('ALL')
    const reset = bar.findAll('button').find(button=>button.text()==='重置筛选')!
    expect(reset.text()).toBe('重置筛选')
    await reset.trigger('click')
    expect(bar.get<HTMLSelectElement>('[aria-label=库存状态]').element.value).toBe('IN_STOCK')
    await view.setProps({ restrictedOnly: true })
    expect(view.get('thead th').text()).toBe('产品名称 / 编码')
    expect(view.text()).not.toContain('登记所选库存出库')
  })
  it('counts only real semi stock fields when a bin letter and product are searched together', async () => {
    const product = { item_code:'00025',item_name:'白兔车衣袖',unit:'件',lot:'012',process_state:'裁片',source_no:'',counterparty:'华康',production_no:'' }
    const view = open([batch('FB-ab12', {...product,quantity:'7',location:'B01',location_label:'一仓 B01'}),
      batch('FB-cd34', {...product,quantity:'2',location:'F01',location_label:'一仓 F01'})])
    await view.setProps({ warehouse:'semi' })
    const input = view.get('input[type=search]')
    await input.setValue('F 00025')
    expect(view.findAll('tbody tr')).toHaveLength(1)
    expect(view.get('tbody tr').text()).toContain('F01')
    expect(view.get('.stock-totals').text()).toContain('筛选内在库批次1批')
    expect(view.get('.stock-total-quantity strong').text()).toBe('2件')
    await input.setValue('AL')
    expect(view.findAll('tbody tr')).toHaveLength(0)
    expect(view.get('.stock-totals').text()).toContain('筛选内在库批次0批')
  })
  it('keeps three semi stock action slots when the role or restriction changes', async () => {
    const view = open([batch('H', { quality_status:'HOLD', rework_available_quantity:'2' }), batch('N')])
    await view.setProps({ warehouse:'semi', canControl:true })
    const slots = () => view.get('tbody tr').findAll('.semi-stock-slots > span')
    expect(slots().map(slot => slot.text())).toEqual(['出库','调仓','更多'])
    await slots()[2]!.get('button').trigger('keydown', {key:'ArrowDown'}); await flushPromises()
    const body = new DOMWrapper(document.body)
    await vi.waitFor(() => expect(document.activeElement).toBe(body.get('[role=menuitem]').element))
    expect(body.findAll('[role=menuitem]').map(option => option.text())).toEqual(['送修','解除暂停','详情'])
    await body.findAll('[role=menuitem]')[0]!.trigger('click'); await flushPromises()
    expect(view.emitted('action')).toContainEqual(['REWORK_SEND','H'])
    await view.setProps({ restrictedOnly:true })
    expect(slots().map(slot => slot.text())).toEqual(['解除暂停','调仓','更多'])
    await view.setProps({ canControl:false })
    expect(slots().map(slot => slot.text())).toEqual(['调仓','','更多'])
    await view.setProps({ canOperate:false })
    expect(slots().map(slot => slot.text())).toEqual(['','','详情'])
    expect(slots()[2]!.find('[aria-haspopup="menu"]').exists()).toBe(false)
  })
  it('shows physical supplier returns separately from issues, only on the affected batch', () => {
    const view = open([batch('A', { outbound_quantity: '1', supplier_returned_quantity: '8' }),
      batch('B', { outbound_quantity: '0', supplier_returned_quantity: '0' })])
    const rows = view.findAll('tbody tr').map(row => row.text())
    expect(rows.find(row => row.includes('退供应商 8 码'))).toContain('出 1')
    expect(rows.filter(row => row.includes('退供应商'))).toHaveLength(1)
  })
  it('shows current quantity and location while keeping batch identifiers in the collapsed history', async () => {
    const view = open([batch('BATCH-1', { quality_status: 'HOLD' })])
    const trigger = view.findAll('tbody button').find(button => button.text() === '详情')!
    trigger.element.focus()
    await trigger.trigger('click'); await flushPromises()
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    expect(dialog.get('h2').text()).toBe('库存批次详情')
    expect(dialog.get('[aria-label="批次概览"] dl').text()).toContain('当前库存0.1 码仓位A / A1')
    expect(dialog.text()).toContain('暂停发料')
    expect(dialog.get('details').attributes('open')).toBeUndefined()
    expect(dialog.get('details').text()).toContain('RECEIPT-BATCH-1')
    const close = dialog.get('[aria-label="关闭库存批次详情"]')
    expect(document.activeElement).toBe(close.element)
    await close.trigger('click'); await flushPromises()
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(document.activeElement).toBe(trigger.element)
  })

  it('keeps restricted batches transferable without offering issue actions, and filters their restriction', async () => {
    const view = open([batch('HOLD', { quality_status: 'HOLD' }), batch('BAD', { quality_status: 'REJECTED' })])
    await view.setProps({ restrictedOnly: true })
    expect(view.find('.stock-check').exists()).toBe(false)
    expect(view.findAll('tbody button').map(button => button.text())).toEqual(['调仓', '详情', '调仓', '详情'])
    await view.get('[aria-label="库存限制类型"]').setValue('REJECTED')
    expect(view.findAll('tbody tr')).toHaveLength(1)
    expect(view.get('tbody').text()).toContain('布料BAD')
    await view.findAll('tbody button').find(button => button.text() === '调仓')!.trigger('click')
    expect(view.emitted('action')).toEqual([['TRANSFER', 'BAD']])
    expect(view.emitted('bulk')).toBeUndefined()
  })
  it('searches all batches before paging and computes exact filtered totals per unit', async () => {
    const view = open(Array.from({ length: 32 }, (_, i) => batch(String(i), { item_name: i >= 30 ? '目标布料' : '其他布料', quantity: i === 31 ? '0.2' : '0.1' })))
    expect(view.findAll('tbody tr')).toHaveLength(30)
    expect(view.find('.stock-search').exists()).toBe(false)
    search.value = '目标布料'; await flushPromises()
    expect(view.findAll('tbody tr')).toHaveLength(2)
    expect(view.get('.stock-total-quantity').text()).toContain('0.3码')
    expect(view.get('.stock-footer').text()).toContain('显示 1–2')
    await view.get('[aria-label="库存原单位"]').setValue('码')
    expect(view.findAll('tbody tr')).toHaveLength(2)
  })
  it('filters warehouse, location, category, source, unit and inclusive original receipt dates', async () => {
    const view = open([batch('A'), batch('B', { warehouse_name: 'B', location_id: 'B1', location_label: 'B / B1', material_category: 'THREAD', unit: '筒', counterparty: '线厂', received_on: '2026-10-12' })])
    await view.get('[aria-label="库存仓位"]').setValue('A1')
    await view.get('[aria-label="库存仓库"]').setValue('B')
    expect(view.get<HTMLSelectElement>('[aria-label="库存仓位"]').element.value).toBe('')
    await view.get('[aria-label="库存物料分类"]').setValue('THREAD')
    await view.get('[aria-label="库存来源单位"]').setValue('线厂')
    await view.get('[aria-label="库存原单位"]').setValue('筒')
    view.findComponent({ name: 'DateRangeFilter' }).vm.$emit('update:modelValue', { start: new CalendarDate(2026, 10, 12), end: new CalendarDate(2026, 10, 12) })
    await flushPromises()
    expect(view.findAll('tbody tr')).toHaveLength(1)
    expect(view.get('tbody').text()).toContain('布料B')
    expect(view.get('.stock-total-quantity').text()).toContain('0.1筒')
    view.findComponent({ name: 'DateRangeFilter' }).vm.$emit('update:modelValue', { start: new CalendarDate(2026, 10, 13), end: undefined })
    await flushPromises(); expect(view.findAll('tbody tr')).toHaveLength(0)
    await view.findAll('button').find(button => button.text() === '清空筛选')!.trigger('click')
    expect(view.findAll('tbody tr')).toHaveLength(2)
    expect(search.value).toBe('')
  })
  it('separates available, unverified, restricted and zero stock without treating pending inspection as blocked', async () => {
    const view = open([batch('READY'), batch('OLD', { location_verified: false }), batch('HOLD', { quality_status: 'HOLD' }), batch('ZERO', { quantity: '0' })], false)
    for (const [state, name] of [['AVAILABLE', 'READY'], ['UNVERIFIED', 'OLD'], ['RESTRICTED', 'HOLD'], ['EMPTY', 'ZERO']]) {
      await view.get('[aria-label="库存状态"]').setValue(state)
      expect(view.findAll('tbody tr')).toHaveLength(1)
      expect(view.get('tbody').text()).toContain('布料' + name)
    }
    expect(view.text()).toContain('只读查看')
    expect(view.find('.stock-check').exists()).toBe(false)
    expect(view.get('.stock-actions').findAll('button').map(button => button.text())).toEqual(['详情'])
    await view.get('.stock-actions button').trigger('click')
    await flushPromises()
    expect(new DOMWrapper(document.body).get('[role="dialog"]').find('.fabric-detail-actions').exists()).toBe(false)
    expect(view.emitted('action')).toBeUndefined()
  })
  it('keeps stable selected batches across sorting, flags hidden choices, and removes unavailable choices after refresh', async () => {
    const a = batch('A'), b = batch('B', { quantity: '10' })
    const view = open([a, b])
    await view.get('[aria-label="选择库存 A"]').setValue(true)
    expect(view.get<HTMLInputElement>('[aria-label="选择当前页可出库库存"]').element.indeterminate).toBe(true)
    await view.get('[aria-label="库存排序"]').setValue('QUANTITY_DESC')
    expect(view.get('tbody tr').text()).toContain('布料B')
    search.value = '布料B'; await flushPromises()
    expect(view.text()).toContain('其中 1 项不在当前页')
    await view.findAll('button').find(button => button.text() === '仅保留当前页选择')!.trigger('click')
    expect(view.text()).not.toContain('其中 1 项不在当前页')
    await view.get('[aria-label="选择库存 B"]').setValue(true)
    await view.setProps({ loading: true })
    expect(view.text()).toContain('已选 1 项库存')
    await view.setProps({ rows: [a, { ...b, quantity: '0' }], loading: false })
    expect(view.text()).not.toContain('已选 1 项库存')
    expect(view.emitted('bulk')).toBeUndefined()
  })
  it('sorts numeric codes, exact six-place quantities and unknown dates predictably without mutating rows', () => {
    const rows = [batch('B10', { quantity: '9007199254.100002', received_on: '' }), batch('B2', { quantity: '9007199254.100001' }), batch('M', { unit: '米', quantity: '1', received_on: '2026-09-01' })]
    expect(sortStockRows(rows, 'ITEM').map(row => row.id)).toEqual(['B2', 'B10', 'M'])
    expect(sortStockRows(rows, 'QUANTITY_ASC').filter(row => row.unit === '码').map(row => row.id)).toEqual(['B2', 'B10'])
    expect(sortStockRows(rows, 'DATE_DESC').map(row => row.id)).toEqual(['B2', 'M', 'B10'])
    expect(sortStockRows(rows, 'DATE_ASC').map(row => row.id)).toEqual(['M', 'B2', 'B10'])
    expect(rows.map(row => row.id)).toEqual(['B10', 'B2', 'M'])
  })
})
