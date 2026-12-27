import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { ref } from 'vue'
import { CalendarDate } from '@internationalized/date'
import { remainingBundles } from '../receiptPackaging'
import SemiStockLedger from '../SemiStockLedger.vue'
import StockLedger from '../WarehouseStockLedger.vue'
import { inventorySearchKey } from '../inventorySearch'
import { sortStockRows } from '../stockLedger'
import type { WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'

const batch = (id: string, values: Partial<WarehouseBatch> = {}): WarehouseBatch => ({
  id, item_code: id, item_name: '布料' + id, unit: '码', process_state: '', material_category: 'FABRIC',
  warehouse_name: 'A', location: 'A1', location_id: 'A1', location_label: 'A / A1', location_verified: true, location_status: 'ACTIVE',
  lot: 'LOT-1', roll_no: 'R1', quantity: '0.1', available_quantity: '0.1', quality_status: 'PENDING_INSPECTION',
  received_on: '2026-10-01', source_no: 'DN-' + id, source_document: 'RECEIPT-' + id, counterparty: '纺织厂', production_no: 'PO-1', ...values,
})
let wrapper: VueWrapper | undefined
const search = ref('')
function open(rows: WarehouseBatch[], canOperate = true, semi = false) {
  search.value = ''
  wrapper = mount(semi ? SemiStockLedger : StockLedger, { attachTo: document.body, props: { rows, warehouse: semi ? 'semi' : 'fabric', canOperate, loading: false }, global: {
    provide: { [inventorySearchKey as symbol]: { search, submitted: ref(0), active: ref(true) } },
    stubs: { RouterLink: { template: '<a><slot /></a>' }, DateRangeFilter: { name: 'DateRangeFilter', props: ['modelValue'], emits: ['update:modelValue'], template: '<button>日期</button>' } },
  } })
  return wrapper
}
afterEach(() => { wrapper?.unmount(); wrapper = undefined })

describe('fabric stock queries and selection', () => {
  it('converts each row separately even when two rolls share one frozen packaging group', () => {
    const common = { receipt_record_id: 'R', packaging_group_id: '1', bundle_standard: '20' }
    const view = open([batch('X', { ...common, quantity: '23' }), batch('Y', { ...common, quantity: '17' }),
      batch('Z', { quantity: '1' })])
    const rows = view.findAll('tbody tr').map(row => row.text())
    expect(rows.filter(text => text.includes('按标准剩余：1整捆＋3码尾料'))).toHaveLength(1)
    expect(rows.filter(text => text.includes('按标准剩余：17码尾料'))).toHaveLength(1)
    expect(rows.filter(text => text.includes('未记整捆标准'))).toHaveLength(1)
    expect(remainingBundles(batch('A', { ...common, quantity: '40' }))).toBe('按标准剩余：2整捆')
    expect(remainingBundles(batch('B', { ...common, quantity: '0' }))).toBe('按标准剩余：0整捆')
    expect(remainingBundles(batch('C', { bundle_standard: '0.1', quantity: '0.300001', unit: '米' })))
      .toBe('按标准剩余：3整捆＋0.000001米尾料')
  })

  it('distinguishes a missing release from a purchase link and a manually unassigned batch', async () => {
    const unassigned = { inventory_status: 'UNASSIGNED', production_no: '' } as const
    const view = open([
      batch('A', { ...unassigned, procurement_receipt: { source_facts: { order_no: 'PO-100' } } }),
      batch('B', { ...unassigned, production_no: 'REL-1' }),
      batch('C', { ...unassigned, procurement_receipt: { source_facts: { release_no: 'REL-2' } } }),
      batch('D', { ...unassigned, subcontract_attribution: { quantity: '0.1', sources: [], shares: [], original_release_nos: ['REL-3'] } }),
      batch('E', { production_no: '', inventory_status: 'COMMON' }),
    ])
    const rows = view.findAll('tbody tr')
    const row = (id: string) => rows.find(r => r.text().includes('布料' + id))!
    expect(row('A').text()).toContain('未关联放产单')
    for (const id of ['B', 'C', 'D']) expect(row(id).text()).toContain('· 无单')
    expect(row('E').text()).toContain('· 共用')
    await row('A').findAll('button').find(b => b.text() === '详情')!.trigger('click')
    await flushPromises()
    expect(new DOMWrapper(document.body).get('[role=dialog]').text()).toContain('库存归属与状态未关联放产单')
  })

  it('shows server-valued remaining processing costs and keeps unknown fees distinct from zero', async () => {
    const cost = { currency: 'CNY', unit_price: '5.700000', raw: { CNY: '4000.00' }, fee: '560.00',
      totals: { CNY: '4560.00' }, pending: '', shares: [] }
    const view = open([
      batch('Ready', { quantity: '800', processing_cost: cost, subcontract_order_id: 'WW-A' }),
      batch('Unknown', { processing_cost: { ...cost, fee: null, unit_price: null, pending: '加工费待核价' } }),
    ], false)
    const rows = view.findAll('tbody tr')
    const known = rows.find(row => row.text().includes('Ready'))!
    expect(known.text()).toContain('成本 ¥4560.00')
    expect(known.text()).toContain('¥5.70 / 码')
    expect(rows.find(row => row.text().includes('Unknown'))!.text()).toContain('加工费待核价')
    await known.findAll('button').find(button => button.text() === '详情')!.trigger('click')
    await flushPromises()
    const detail = new DOMWrapper(document.body).get('[aria-label="委外结存成本"]').text()
    expect(detail).toContain('原料费¥4000.00')
    expect(detail).toContain('加工费¥560.00')
    expect(detail).toContain('WW-A')
  })

  it('separates net outbound and rework in the row and batch details', async () => {
    const view = open([batch('RW', { outbound_quantity:'2', rework_quantity:'3' })])
    const row = view.get('tbody tr')
    expect(row.text()).toContain('出 2')
    expect(row.text()).toContain('委外退厂返工 3 码')
    await row.findAll('button').find(b => b.text() === '详情')!.trigger('click')
    await flushPromises()
    expect(new DOMWrapper(document.body).get('[role=dialog]').text()).toContain('委外退厂返工3 码')
  })
  it('送修单独扣减库存，只有原单齐全及数量相符才拆分领料、加工和包装', async () => {
    const item=batch('A',{quantity:'473',unit:'双',inbound_quantity:'500',outbound_quantity:'0',rework_quantity:'27'})
    const view=open([item],true,true)
    const figures=()=>view.get('tbody td[data-label="当前库存"]').text().replace(/\s+/g,'')
    expect(figures()).toContain('473双')
    expect(figures()).toContain('入库500')
    expect(figures()).toContain('送修27')
    expect(figures()).not.toContain('出0')
    const issue=(kind:string,n:string,id:string,reversed=false)=>({id,kind,reversed,data:{batch_id:'A',quantity:n}} as WarehouseDocument)
    const docs=[issue('ISSUE','1.25','L1'),issue('ISSUE','5','L2',true),issue('PACK_SEND','2','B'),issue('PROCESS_SEND','3.75','P'),issue('REWORK_SEND','27','R')]
    const mixed={...item,quantity:'466',outbound_quantity:'7.00'}
    await view.setProps({rows:[mixed],notices:new Map(docs.map(r=>[r.id,r]))})
    for(const text of ['领料1.25','发包装2','加工发出3.75','送修27'])expect(figures()).toContain(text)
    expect(figures().split('送修').length).toBe(2)
    await view.setProps({notices:new Map([['L1',docs[0]!]])})
    expect(figures()).not.toContain('领料')
    expect(figures()).toContain('出库7')
    expect(figures()).toContain('送修27')
  })

  it('keeps semi-finished stock filters and their reset action outside the fabric layout', async () => {
    const view = open([batch('A', { quality_status: 'HOLD' })], true, true)
    expect(view.findAll('thead th').map(cell => cell.text())).toContain('产品名称 / 编码')
    const bar = view.get('.stock-filters')
    expect(bar.classes()).not.toContain('fabric-filter-grid')
    expect(bar.get<HTMLSelectElement>('[aria-label=库存状态]').element.value).toBe('IN_STOCK')
    expect(bar.find('.fabric-filter-clear').exists()).toBe(false)
    await bar.get('[aria-label=库存状态]').setValue('ALL')
    const reset = bar.findAll('button').find(button=>button.text()==='清空筛选')!
    expect(reset.text()).toBe('清空筛选')
    await reset.trigger('click')
    expect(bar.get<HTMLSelectElement>('[aria-label=库存状态]').element.value).toBe('IN_STOCK')
    await view.setProps({ restrictedOnly: true })
    expect(view.get('thead th').text()).toBe('产品名称 / 编码')
    expect(view.text()).not.toContain('登记所选库存出库')
  })
  it('counts only real semi stock fields when a bin letter and product are searched together', async () => {
    const product = { item_code:'00025',item_name:'白兔车衣袖',unit:'件',lot:'012',process_state:'裁片',source_no:'',counterparty:'华康',production_no:'' }
    const view = open([batch('FB-ab12', {...product,quantity:'7',location:'B01',location_label:'一仓 B01'}),
      batch('FB-cd34', {...product,quantity:'2',location:'F01',location_label:'一仓 F01'})], true, true)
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
  it('keeps physical, held and defective stock by unit without double-counting a batch or offering it for issue', async () => {
    const defect = batch('D', { unit: '只', quantity: '3', available_quantity: '0', batch_bucket: 'DEFECT_PENDING' })
    const view = open([batch('A', { unit: '只', quantity: '7', available_quantity: '7' }),
      batch('H', { unit: '只', quantity: '2', available_quantity: '0', quality_status: 'HOLD' }),
      batch('X', { unit: '片', quantity: '5', available_quantity: '5' }), defect], true, true)
    await view.setProps({ defectRows: [defect] })
    const totals = () => view.findAll('.stock-total-quantity').map(block => block.text().replace(/\s/g,''))
    expect(totals()).toEqual(['实物12只可发7受限2不良3','实物5片可发5'])
    await view.get('[aria-label=库存状态]').setValue('DEFECT')
    expect(totals()).toEqual(['实物3只可发0不良3'])
    expect(view.get('tbody input').attributes('disabled')).toBeDefined()
    await view.get('[aria-label=库存状态]').setValue('AVAILABLE')
    expect(totals()).toEqual(['实物7只可发7','实物5片可发5'])
  })
  it('keeps stock actions on the ledger and links each restricted batch to it without duplicating transfer', async () => {
    const view = open([batch('H', { quality_status:'HOLD', rework_available_quantity:'2' }), batch('N')], true, true)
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
    expect(view.findAll('tbody button').map(b=>b.text())).toEqual(['解除暂停','更多'])
    expect(view.get('tbody a').text()).toContain('台账')
    await view.setProps({ canControl:false })
    expect(view.findAll('tbody button').map(b=>b.text())).toEqual(['更多'])
    expect(view.get('tbody a').text()).toContain('台账')
    await view.setProps({ canOperate:false })
    expect(view.findAll('tbody button').map(b=>b.text())).toEqual(['详情'])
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
    const trigger = view.findAll<HTMLButtonElement>('tbody button').find(button => button.text() === '详情')!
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

  it('keeps the original hold notice after a transfer and limits the linked stock view to the exact batch', async () => {
    const notice = {id:'hold-54',kind:'STOCK_HOLD',business_date:'2026-12-13',actor_name:'主管周',
      data:{batch_id:'A',reason:'右脚车线待复查',responsible_person:'陈姐'}} as WarehouseDocument
    const rows = ['A','B'].map(id=>batch(id,{quality_status:'HOLD',quantity:id==='A'?'7':'5',available_quantity:'0',stock_hold_id:notice.id}))
    const view = open(rows,true,true)
    await view.setProps({restrictedOnly:true,notices:new Map([[notice.id,notice]])})
    for(const row of view.findAll('tbody tr')){
      expect(row.text()).toContain('右脚车线待复查')
      expect(row.text()).not.toContain('调仓')
    }
    await view.findAll('tbody tr')[1]!.get('button').trigger('click')
    await flushPromises()
    const detail=new DOMWrapper(document.body).get('[role=dialog]')
    expect(detail.text()).toContain('陈姐')
    expect(detail.text()).toContain('2026-12-13')
    expect(detail.text()).not.toContain('调仓')
    await detail.get('[aria-label="关闭库存批次详情"]').trigger('click')
    await view.setProps({restrictedOnly:false,focusBatch:'B'})
    expect(view.findAll('tbody tr')).toHaveLength(1)
    expect(view.get('tbody tr').text()).toContain('布料B')
    expect(view.get('.stock-totals').text()).toContain('5码')
    await view.findAll('tbody button').find(b=>b.text()==='调仓')!.trigger('click')
    expect(view.emitted('action')).toEqual([['TRANSFER','B']])
    await view.setProps({focusBatch:'missing'})
    expect(view.findAll('tbody tr')).toHaveLength(0)
    await view.findAll('button').find(b=>b.text()==='查看全部库存')!.trigger('click')
    expect(view.emitted('clear-focus')).toHaveLength(1)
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
    expect(view.get<HTMLInputElement>('[aria-label="选择当前页有仓位的库存"]').element.indeterminate).toBe(true)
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
  it('核对跨筛选已选批次时只移出指定的那项，不办出库或盘点', async () => {
    const a=batch('QA',{quantity:'6', available_quantity:'6', lot:'LEFT', source_no:'RK-01', semi_origin:{line:'02',part:'左耳'}})
    const b=batch('QB',{quantity:'4', available_quantity:'4', lot:'RIGHT',source_no:'RK-02',semi_origin:{line:'03',part:'右耳'}})
    const view=open([a,b],true,true)
    await view.setProps({warehouse:'semi',identity:'keeper'})
    await view.get('thead input[type=checkbox]').setValue(true)
    await view.get('input[type=search]').setValue('RIGHT'); await flushPromises()
    expect(view.get('.stock-selection').text()).toContain('其中 1 项不在当前页')
    const inspect=view.get('[aria-label="出库 · 查看已选 2 项库存"]')
    await inspect.trigger('click'); await flushPromises()
    const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
    const left=dialog.findAll('li').find(row=>row.text().includes('左耳'))!
    expect(left.text()).toContain('RK-01 · 行 02')
    expect(left.text()).toContain('不在当前页')
    await left.get('button').trigger('click')
    expect(dialog.text()).not.toContain('左耳')
    expect(dialog.text()).toContain('右耳')
    await dialog.get('[aria-label="关闭已选库存"]').trigger('click')
    await flushPromises()
    expect(view.get('.stock-selection').text()).toContain('已选 1 项库存')
    expect(view.get('.stock-selection').text()).not.toContain('不在当前页')
    expect(view.emitted('bulk')).toBeUndefined()
    expect(view.emitted('action')).toBeUndefined()
  })
  it('keeps count-only selected held and defective batches separate from normal bulk issue and requires explicit invalid removal',async()=>{
    const normal=batch('N',{quantity:'5',available_quantity:'5',batch_bucket:'NORMAL'})
    const held=batch('H',{quantity:'4',available_quantity:'0',quality_status:'HOLD',batch_bucket:'NORMAL'})
    const defect=batch('D',{quantity:'3',available_quantity:'0',quality_status:'REJECTED',batch_bucket:'DEFECT_PENDING'})
    const view=open([normal,held], true, true)
    await view.setProps({warehouse:'semi',identity:'keeper',defectRows:[defect]})
    const row=(id:string)=>view.findAll('tbody tr').find(r=>r.text().includes('布料'+id))!
    expect(row('H').get('input[type=checkbox]').attributes('disabled')).toBeDefined()
    await row('N').get('input[type=checkbox]').setValue(true)
    const b=(text:string)=>view.findAll('button').find(x=>x.text()===text)!
    await b('切换盘点选批').trigger('click')
    expect(view.get('.stock-selection').text()).toContain('勾选正式仓位的可盘批次')
    expect(view.get('.stock-selection').text()).not.toContain('勾选库存可批量出库')
    expect(b('登记所选库存出库')).toBeUndefined()
    await row('H').get('input[type=checkbox]').setValue(true)
    await row('D').get('input[type=checkbox]').setValue(true)
    expect(view.get('.stock-selection').text()).toContain('已选 2 项库存')
    await view.setProps({defectRows:[]})
    expect(view.get('.stock-selection').text()).toContain('1 项已失效')
    expect(b('盘点所选库存').attributes('disabled')).toBeDefined()
    await b('移除失效选中').trigger('click')
    expect(view.get('.stock-selection').text()).toContain('已选 1 项库存')
    await b('切回出库选批').trigger('click')
    expect(row('N').get<HTMLInputElement>('input[type=checkbox]').element.checked).toBe(true)
    expect(row('H').get<HTMLInputElement>('input[type=checkbox]').element.checked).toBe(false)
    await view.setProps({identity:'keeper2'})
    expect(row('N').get<HTMLInputElement>('input[type=checkbox]').element.checked).toBe(false)
    expect(view.emitted('bulk')).toBeUndefined()
  })

})
