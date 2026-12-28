import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter, type LocationQueryRaw } from 'vue-router'
import { ref } from 'vue'
import { subcontractApi, type OrderEvent, type Output, type SubOrder, type SubWorkspace } from '@/api/fabricSubcontract'
import { warehouseOperationsApi, type WarehouseBatch } from '@/api/warehouseOperations'
import FabricSubcontractOrderForm from '../FabricSubcontractOrderForm.vue'
import FabricSubcontractActionForm from '../FabricSubcontractActionForm.vue'
import FabricSubcontractProgress from '../FabricSubcontractProgress.vue'
import FabricSubcontractWorkspace from '../FabricSubcontractWorkspace.vue'
import { sendableSubcontractInputs } from '../operations'
import { inventorySearchKey } from '../inventorySearch'
vi.mock('@/stores/auth', () => ({useAuthStore: () => ({currentUser:{id:'operator'}, authorizationVersion:1})}))
afterEach(() => { vi.restoreAllMocks() })

const data: SubWorkspace = {
  revision: 2, can_correct: true, can_operate: true, can_manage: true, locations: [], orders: [], stock: [],
  materials: [{ id:'output', item_code:'BIND', item_name:'黑色捆条', unit:'米', material_category:'ACCESSORY' }],
  processors: [{ id:'factory', code:'F1', name:'加工厂一', active:true, processes:['捆条','电绣'], phone:'', contact:'' }],
}

describe('subcontract ledger completed-order visibility', () => {
  const complete: Output = {...data.materials[0]!, planned:'12', delivered:'12', received:'12', available:'12',
    outstanding:'0.000000', uncounted:'0.0', undelivered:'0'}
  const send = {id:'S1', kind:'SEND', target_id:'raw', business_date:'2026-11-01', recorded_at:'',
    item_name:'原料', unit:'米', quantity:'3', actor:'仓管', voucher:'S-1', voided:false, stock_id:'FB-1'} as const
  const closure = {...send, id:'C1', kind:'CLOSE', target_id:'WW-closed', business_date:'2026-11-03', reason:'双方确认少回'} as const
  const closed: SubOrder = {id:'WW-closed', process:'捆条', processor:data.processors[0]!, business_date:'2026-11-01',
    due_date:'2026-11-07', source_no:'混合样本 归档专属', inputs:[], outputs:[{...complete, outstanding:'1', uncounted:'0'}],
    batches:[], other_movements:[], events:[send, closure], closure}
  const received: SubOrder = {...closed, id:'WW-received', source_no:'归档专属', outputs:[complete], closure:undefined, events:[]}
  const partiallyReceived: SubOrder = {...received, id:'WW-partial', source_no:'混合样本',
    outputs:[complete, {...complete, id:'line-2', received:'2', outstanding:'10', uncounted:'0'}]}
  const pendingCount: SubOrder = {...received, id:'WW-count', source_no:'待点收', outputs:[{...complete, uncounted:'0.000001'}]}
  const awaiting: SubOrder = {...partiallyReceived, id:'WW-awaiting', source_no:'刚开单', outputs:[]}
  const mixed = [partiallyReceived, closed, received, pendingCount, awaiting]

  async function open(orders = mixed, options: {mode?: 'orders' | 'processors'; query?: LocationQueryRaw; readonly?: boolean; sign?: boolean} = {}) {
    const response = {...data, orders, can_confirm_settlement: options.sign, can_operate:!options.readonly, can_correct:!options.readonly}
    const workspace = vi.spyOn(subcontractApi, 'workspace').mockResolvedValue(response)
    const processors = vi.spyOn(subcontractApi, 'processors').mockResolvedValue(response)
    const router = createRouter({history:createMemoryHistory(), routes:[{path:'/inventory', component:{template:'<div />'}}]})
    await router.push({path:'/inventory', query:options.query})
    const search = ref('')
    const wrapper = mount(FabricSubcontractWorkspace, {props:{mode:options.mode ?? 'orders'}, global:{plugins:[router],
      provide:{[inventorySearchKey]:{search, submitted:ref(0), active:ref(true)}}}})
    await flushPromises()
    const ids = () => wrapper.findAll('[data-order-id]').map(row => row.attributes('data-order-id'))
    const filter = (name: string) => wrapper.findAll('[aria-label="委外单状态"] button').find(b => b.text().startsWith(name))!
    const button = (name: string) => wrapper.findAll('button').find(item => item.text() === name)!
    return {wrapper, workspace, processors, router, search, ids, filter, button}
  }

  it('defaults to all orders in ledger order and separates counts for read-only users', async () => {
    const list = await open(mixed, {readonly:true})
    expect(list.ids()).toEqual(mixed.map(order => order.id))
    expect(list.filter('全部').attributes('aria-pressed')).toBe('true')
    expect(list.filter('全部').text()).toContain('5')
    expect(list.wrapper.text()).not.toContain('新建委外单')
    for (const [label, ids] of [
      ['进行中', ['WW-partial', 'WW-count', 'WW-awaiting']],
      ['已收齐', ['WW-received']],
      ['已结单', ['WW-closed']],
    ] as const) {
      const button = list.filter(label)
      expect(button.text()).toContain(String(ids.length))
      await button.trigger('click')
      expect(button.attributes('aria-pressed')).toBe('true')
      expect(list.ids()).toEqual(ids)
    }
    await list.filter('全部').trigger('click')
    expect(list.ids()).toEqual(mixed.map(order => order.id))
    expect(list.workspace).toHaveBeenCalledOnce()
    list.wrapper.unmount()
  })

  it('refreshes revoked signing rights on retry without forgetting an uncertain confirmation', async () => {
    const key = 'fabric-subcontract:huakang-c:operator:orders'
    const saved = JSON.stringify({ path: '/settlements', body: { request_id: 'uncertain' } })
    sessionStorage.setItem(key, saved)
    const save = vi.spyOn(subcontractApi, 'save').mockRejectedValue({ response: { status: 403 } })
    const { wrapper, workspace, button } = await open([], { sign: true })
    workspace.mockResolvedValue({ ...data, can_confirm_settlement: false })
    await button('按原请求核对').trigger('click')
    await flushPromises()
    expect(save).toHaveBeenCalledOnce()
    expect(sessionStorage.getItem(key)).toBe(saved)
    expect(wrapper.text()).not.toContain('按原请求核对')
    expect(wrapper.text()).toContain('当前无权确认应付')
    wrapper.unmount()
    sessionStorage.removeItem(key)
  })

  it('prevents a keeper from replaying a saved settlement after a permission change', async () => {
    const key = 'fabric-subcontract:huakang-c:operator:orders'
    sessionStorage.setItem(key, JSON.stringify({ path: '/settlements', body: { request_id: 'prior' } }))
    const save = vi.spyOn(subcontractApi, 'save')
    const { wrapper } = await open()
    expect(wrapper.text()).not.toContain('按原请求核对')
    expect(wrapper.text()).toContain('当前无权确认应付')
    await wrapper.findAll('button').find(b => b.text().includes('清除本机重试提示'))!.trigger('click')
    expect(sessionStorage.getItem(key)).toBeNull()
    expect(save).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('binds the delivery to its output and withholds manual close until the arrival is counted', async () => {
    const line = { ...complete, unit: '码', planned: '4', delivered: '1', undelivered: '3',
      received: '0', available: '0', outstanding: '4', uncounted: '1' }
    const delivery = { ...send, id:'delivery-1', target_id:line.id, kind:'DELIVER' as const, remaining:'1', voucher:'到货-1' }
    const before = await open([{ ...pendingCount, outputs: [line], events:[delivery] }], { query: { subcontract_id: 'WW-count' } })
    expect(before.wrapper.get('[aria-label="办理点收 到货-1"]').text()).toBe('办理点收')
    expect(before.button('登记到货')).toBeDefined()
    expect(before.button('手动结单')).toBeUndefined()
    before.wrapper.unmount()
    const after = await open([{ ...pendingCount, outputs: [{ ...line, received: '1', available: '1',
      uncounted: '0', outstanding: '3' }] }], { query: { subcontract_id: 'WW-count' } })
    expect(after.button('手动结单')).toBeDefined()
    expect(after.wrapper.get('[aria-label="单内操作"]').text()).not.toContain('办理点收')
    after.wrapper.unmount()
  })

  it('counts a fully received closed order once and keeps empty filters usable', async () => {
    const list = await open([{...closed, outputs:[complete]}, received])
    expect(list.filter('已收齐').text()).toContain('1')
    expect(list.filter('已结单').text()).toContain('1')
    expect(list.filter('进行中').text()).toContain('0')
    await list.filter('进行中').trigger('click')
    expect(list.wrapper.get('.sub-empty').text()).toContain('暂无进行中委外单')
    await list.filter('已收齐').trigger('click')
    expect(list.ids()).toEqual(['WW-received'])
    await list.filter('已结单').trigger('click')
    expect(list.ids()).toEqual(['WW-closed'])
    list.wrapper.unmount()
  })

  it('updates every count from the search and keeps the selected category', async () => {
    const list = await open()
    await list.filter('进行中').trigger('click')
    list.search.value = '混合样本'
    await flushPromises()
    expect(list.ids()).toEqual(['WW-partial'])
    expect(list.filter('全部').text()).toContain('2')
    expect(list.filter('已收齐').text()).toContain('0')
    expect(list.filter('已结单').text()).toContain('1')
    list.search.value = '归档专属'
    await flushPromises()
    expect(list.ids()).toEqual([])
    await list.filter('全部').trigger('click')
    expect(list.ids()).toEqual(['WW-closed','WW-received'])
    expect(list.search.value).toBe('归档专属')
    expect(list.workspace).toHaveBeenCalledOnce()
    list.wrapper.unmount()
  })

  it('keeps the dashboard open scope and includes received orders awaiting closure', async () => {
    const list = await open(mixed, {query:{subcontract_scope:'open'}})
    expect(list.ids()).toEqual(['WW-partial','WW-received','WW-count','WW-awaiting'])
    expect(list.wrapper.text()).toContain('已收齐 · 待结案')
    expect(list.wrapper.find('.sub-filters').exists()).toBe(false)
    await list.wrapper.get('.sub-orders-head a').trigger('click')
    await flushPromises()
    expect(list.ids()).toEqual(mixed.map(order => order.id))
    expect(list.filter('全部').attributes('aria-pressed')).toBe('true')
    list.wrapper.unmount()
  })

  it.each([{subcontract_id:'WW-closed'}, {raw_return_from:'FB-1'}])('opens a closed order through %j and returns to all orders', async query => {
    const list = await open(mixed, {query, readonly:true})
    expect(list.wrapper.get('.sub-head').text()).toContain('已结单')
    expect(list.wrapper.get('.sub-head').text()).toContain('WW-closed')
    expect(list.wrapper.find('.sub-filters').exists()).toBe(false)
    await list.button('返回台账').trigger('click')
    await flushPromises()
    expect(list.router.currentRoute.value.query).toEqual({})
    expect(list.filter('全部').attributes('aria-pressed')).toBe('true')
    expect(list.ids()).toContain('WW-closed')
    list.wrapper.unmount()
  })

  it('updates completed counts after manual close and keeps the current list preference on return', async () => {
    const list = await open()
    await list.filter('进行中').trigger('click')
    await list.button('查看委外单').trigger('click')
    await list.button('手动结单').trigger('click')
    const form = list.wrapper.getComponent(FabricSubcontractActionForm)
    await form.get('input[maxlength="255"]').setValue('确认少回')
    list.workspace.mockResolvedValueOnce({...data, orders:[{...partiallyReceived, closure}, ...mixed.slice(1)]})
    vi.spyOn(subcontractApi, 'save').mockResolvedValue({order_id:'WW-partial'})
    await form.get('form').trigger('submit')
    await flushPromises()
    await list.button('返回台账').trigger('click')
    await flushPromises()
    expect(list.filter('已结单').text()).toContain('2')
    expect(list.filter('进行中').attributes('aria-pressed')).toBe('true')
    expect(list.ids()).toEqual(['WW-count','WW-awaiting'])
    list.wrapper.unmount()
  })

  it('leaves the processor catalog unchanged', async () => {
    const list = await open([closed], {mode:'processors'})
    expect(list.wrapper.text()).toContain('加工厂一')
    expect(list.wrapper.find('.sub-filters').exists()).toBe(false)
    expect(list.workspace).not.toHaveBeenCalled()
    expect(list.processors).toHaveBeenCalledOnce()
    list.wrapper.unmount()
  })

  it('groups mixed-unit products under one order header and keeps empty orders reachable', async () => {
    const multi: SubOrder = {...partiallyReceived, customer_name:'样本客户',
      outputs:[{...complete, reworked:'2'}, {...complete, id:'second', item_name:'蓝色贴合布', unit:'码',
        planned:'8', received:'3', available:'1', outstanding:'5', undelivered:'5'}]}
    const list = await open([multi, awaiting])
    const group = list.wrapper.get('[data-order-id="WW-partial"]')
    expect(group.get('.sub-order-group-head').text()).toContain('客户 样本客户')
    expect(group.findAll('button').map(button => button.text())).toEqual(['查看委外单'])
    const axes = group.findAllComponents(FabricSubcontractProgress)
    expect(axes).toHaveLength(2)
    expect(axes[0]!.text()).toContain('仓内可领 12 米')
    expect(axes[0]!.get('.axis-branch').text()).toBe('退厂返工 2 米')
    expect(axes[1]!.text()).toContain('仓内可领 1 码')
    expect(axes[1]!.find('.axis-branch').exists()).toBe(false)
    const empty = list.wrapper.get('[data-order-id="WW-awaiting"]')
    expect(empty.text()).toContain('捆条 · 加工厂一')
    expect(empty.text()).toContain('WW-awaiting')
    expect(empty.get('button').text()).toBe('查看委外单')
    await empty.get('button').trigger('click')
    expect(list.wrapper.get('.sub-head').text()).toContain('WW-awaiting')
  })

  it('shows the shared axis and history in readonly detail without writing controls', async () => {
    const readOrder = {...pendingCount, events:[send]}
    const list = await open([readOrder], {readonly:true})
    const card = list.wrapper.get('[data-order-id="WW-count"]')
    expect(card.get('.sub-order-group-head').text()).toContain('交期 2026-11-07')
    expect(card.find('.axis-actions').exists()).toBe(false)
    expect(card.get('.sub-order-group-head button').text()).toBe('查看委外单')
    await card.get('button').trigger('click')
    expect(list.wrapper.get('.sub-products').findAllComponents(FabricSubcontractProgress)).toHaveLength(1)
    expect(list.wrapper.text()).toContain('单内流水')
    expect(list.wrapper.find('[aria-label="单内操作"]').exists()).toBe(false)
    expect(list.wrapper.findAll('button').map(button => button.text())).toEqual(['打印订购单','返回台账'])
  })

  it.each([
    [2, '1', 'waiting', '有暂停 / 不合格库存'],
    [2, '0', 'complete', '仓内可领 0 米'],
    [3, '0', 'waiting', '批次状态待核对'],
  ])('checks retained restricted stock after rework with ledger revision %i and balance %s', async (revision, quantity, state, hint) => {
    const order = {...closed, outputs:[{...complete, available:'0', reworked:'2'}],
      events:[{...send, kind:'RECEIVE' as const, output_id:complete.id}]}
    const stock = [{...data.materials[0], id:'bin-child', original_batch_id:'FB-1', quantity, quality_status:'HOLD'} as WarehouseBatch]
    const ledger = vi.spyOn(warehouseOperationsApi, 'workspace').mockResolvedValue({
      revision, stock, documents:[], permissions:{read:true, operate:false, correct:false, quality:false},
    })
    const list = await open([order], {query:{subcontract_id:order.id}, readonly:true})
    expect(ledger).toHaveBeenCalledExactlyOnceWith('fabric')
    const last = list.wrapper.findAll('.sub-products .axis-steps li')[2]!
    expect(last.attributes('data-state')).toBe(state)
    expect(last.text()).toContain(hint)
    await list.button('返回台账').trigger('click')
    await list.filter('已结单').trigger('click')
    expect(ledger).toHaveBeenCalledOnce()
  })
})

describe('subcontract ledger progress', () => {
  const output: Output = { ...data.materials[0]!, planned:'120', delivered:'100', received:'90', available:'40',
    outstanding:'30', uncounted:'10', undelivered:'20' }
  const order: SubOrder = { id:'order', process:'捆条', processor:data.processors[0]!, business_date:'2026-01-01',
    due_date:'2026-11-28', source_no:'', inputs:[], outputs:[output], events:[], batches:[], other_movements:[] }
  const event = {id:'E1', kind:'ISSUE', target_id:'batch', output_id:output.id, business_date:'2026-11-30',
    recorded_at:'', item_name:output.item_name, unit:'米', quantity:'0.1', actor:'仓管', voucher:'001', voided:false} satisfies OrderEvent
  const movement = {id:'M1', kind:'ISSUE', unit:'米', item_name:output.item_name, quantity:'0.2', reversed:false,
    business_date:'2026-11-30', actor:'仓管', voucher:'002', recipient:'裁床', destination:'领料'} satisfies SubOrder['other_movements'][number]
  const full: Output = {...output, received:'120', delivered:'120', outstanding:'0', uncounted:'0', undelivered:'0', available:'0'}
  const raw = {...data.materials[0]!, id:'raw', lot:'L', roll_no:'R', location_id:'bin', location:'A', sent:'0', planned:'12'}

  it('uses three nodes and shows actual receipts, pending counts and factory shortfall separately', () => {
    const row = mount(FabricSubcontractProgress, { props:{order, output} })
    expect(row.findAll('.axis-steps h3').map(step => step.element.firstChild?.textContent)).toEqual(['下单应回', '回仓实收', '仓内领出'])
    expect(row.findAll('.axis-steps li').map(step => step.attributes('data-state'))).toEqual(['complete', 'current', 'current'])
    expect(row.findAll('.axis-values strong').map(value => value.text())).toEqual(['120 米', '90 米', '0 米'])
    expect(row.get('.sub-pending-count').text()).toBe('待点收 10 米')
    expect(row.text()).toContain('待点收 10 米 · 厂欠 20 米')
    expect(row.text()).toContain('仓内可领 40 米')
  })
  it('closes after counting with a reason and keeps actual receipts separate from the closure shortfall', async () => {
    const wrapper = mount(FabricSubcontractActionForm, { props:{data, order, stage:'CLOSE', locked:false} })
    await wrapper.get('input[maxlength="255"]').setValue('双方确认余数损耗')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('待点收')
    expect(wrapper.emitted('save')).toBeUndefined()
    const counted = {...output, received:'100', available:'100', outstanding:'20', uncounted:'0'}
    await wrapper.setProps({order:{...order, outputs:[counted]}})
    expect(wrapper.text()).toContain('余下 20 米')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')?.[0]).toEqual(['/orders/order/actions', expect.objectContaining({
      kind:'CLOSE', target_id:'order', reason:'双方确认余数损耗', quantity:null,
    })])
    const closed = {...counted, outstanding:'0', undelivered:'0', closed_shortfall:'20'}
    const closure = {id:'C1', kind:'CLOSE', target_id:order.id, business_date:'2026-01-05', recorded_at:'',
      item_name:'', unit:'', quantity:'', actor:'仓管', voucher:order.id, voided:false} as const
    const progress = mount(FabricSubcontractProgress, {props:{order:{...order, closure, outputs:[closed]}, output:closed}})
    expect(progress.findAll('.axis-values strong')[1]!.text()).toBe('100 米')
    expect(progress.text()).toContain('已结单 · 结单少回 20 米')
    expect(progress.text()).not.toContain('厂欠')
    await progress.setProps({output:full})
    expect(progress.text()).toContain('已结单 · 已收齐')
  })
  it('updates an individual product when a receipt is corrected and keeps its unit', async () => {
    const other: Output = {...full, id:'second', item_code:'B2', unit:'件', planned:'5', delivered:'5', received:'5'}
    const row = mount(FabricSubcontractProgress, {props:{order:{...order, outputs:[output, other]}, output:other}})
    expect(row.findAll('.axis-steps li')[2]!.attributes('data-state')).toBe('complete')
    expect(row.findAll('.axis-values strong')[1]!.text()).toBe('5 件')
    await row.setProps({output:{...other, received:'0', uncounted:'5', outstanding:'5'}})
    expect(row.get('.sub-pending-count').text()).toBe('待点收 5 件')
    expect(row.findAll('.axis-steps li').map(step => step.attributes('data-state'))).toEqual(['complete', 'current', 'waiting'])
  })
  it('切账全退保留计划，不再提示待发或把计划作为厂欠', async () => {
    const pending = {...output, delivered:'0', received:'0', available:'0', outstanding:'120', uncounted:'0', undelivered:'120'}
    const carried = {...raw, cutover_raw_outside:'12', sent:'12', net_sent:'0', returned:'12'}
    const base = {...order, outputs:[pending], inputs:[carried]}
    const row = mount(FabricSubcontractProgress, {props:{output:pending, order:base}})
    expect(row.text()).toContain('120 米')
    expect(row.text()).toContain('厂欠 0 米')
    expect(row.text()).not.toContain('待发')
    await row.setProps({order:{...base, inputs:[{...carried, net_sent:'1', returned:'11'}]}})
    expect(row.text()).toContain('厂欠 120 米')
    await row.setProps({order:{...base, outputs:[{...pending, reworked:'1'}]}})
    expect(row.text()).toContain('厂欠 120 米')
  })
  it('distinguishes raw selection, dispatch and factory signoff before receipt', async () => {
    const pending: Output = {...output, delivered:'0', received:'0', available:'0', outstanding:'120', uncounted:'0', undelivered:'120'}
    const base = {...order, outputs:[pending]}
    const row = mount(FabricSubcontractProgress, {props:{output:pending, order:base}})
    expect(row.text()).toContain('待选原料')
    await row.setProps({order:{...base, inputs:[raw]}})
    expect(row.text()).toContain('已选料，待发出')
    expect(row.findAll('.axis-steps li').map(step => step.attributes('data-state'))).toEqual(['current', 'waiting', 'waiting'])
    await row.setProps({order:{...base, inputs:[{...raw, sent:'12', net_sent:'11'}]}})
    expect(row.text()).toContain('原料部分发出')
    await row.setProps({order:{...base, inputs:[{...raw, sent:'12'}]}})
    expect(row.text()).toContain('原料已发齐')
    expect(row.findAll('.axis-steps li').map(step => step.attributes('data-state'))).toEqual(['complete', 'current', 'waiting'])
    await row.setProps({order:{...base, inputs:[{...raw, sent:'12'}], events:[{...event, kind:'SEND', remaining:'0'}]}})
    expect(row.text()).toContain('原料已发齐 · 厂已签收')
    await row.setProps({order:{...base, inputs:[raw], outputs:[pending, {...output, id:'second'}]}})
    expect(row.findAll('.axis-steps li')[0]!.attributes('data-state')).toBe('complete')
  })

  it('工程计划按料号合计跨卷净发进度，单卷发完不代表全部发齐', async () => {
    const plan = {...raw, id:'m', planned:'12', net_sent:'0'}
    const row = mount(FabricSubcontractProgress, {props:{output, order:{...order, inputs:[], requirements:[plan]}}})
    expect(row.text()).toContain('按单待发')
    const a = {...raw, planned:'8', sent:'8', net_sent:'8'}
    await row.setProps({order:{...order, inputs:[a], requirements:[{...plan,net_sent:'8'}]}})
    expect(row.text()).toContain('原料部分发出')
    await row.setProps({order:{...order, inputs:[{...a,net_sent:'6',returned:'2'}, {...a,id:'b',net_sent:'6'}],
      requirements:[{...plan, net_sent:'12'}]}})
    expect(row.text()).toContain('原料已发齐')
  })
  it('adds raw returns exactly within each original unit', () => {
    const inputs = [{...raw, returned:'0.1'}, {...raw, id:'raw-2', returned:'0.2'},
      {...raw, id:'raw-3', unit:'公斤', returned:'1'}, {...raw, id:'raw-4', unit:'码', returned:'0'}]
    const row = mount(FabricSubcontractProgress, {props:{order:{...order, inputs}, output}})
    expect(row.text()).toContain('原料已退 0.3 米、1 公斤')
  })

  it('adds effective order and stock issues exactly and keeps returns, rework and available stock separate', () => {
    const events: OrderEvent[] = [event, {...event, voided:true, quantity:'999'}, {...event, output_id:'other', quantity:'9'},
      {...event, kind:'REWORK', quantity:'8'}]
    const other_movements: SubOrder['other_movements'] = [
      {...movement, item_name:'单产物的历史名称'}, {...movement, reversed:true, quantity:'10'},
      {...movement, kind:'RETURN', quantity:'0.05'}, {...movement, kind:'RETURN', reversed:true, quantity:'3'},
      {...movement, kind:'TRANSFER', quantity:'4'}, {...movement, kind:'CORRECTION', quantity:'5'},
    ]
    const product = {...full, available:'130', reworked:'1'}
    const row = mount(FabricSubcontractProgress, {props:{order:{...order, outputs:[product], events, other_movements}, output:product}})
    expect(row.findAll('.axis-values strong')[2]!.text()).toBe('0.3 米')
    expect(row.text()).toContain('仓内可领 130 米')
    expect(row.text()).toContain('车间已退 0.05 米')
    expect(row.findAll('.axis-steps li')[2]!.attributes('data-state')).toBe('current')
  })

  it('attributes stock issues by product and unit without dividing ambiguous movements', async () => {
    const other = {...output, id:'second', unit:'码'}
    const other_movements = [movement, {...movement, unit:'码', quantity:'80'}, {...movement, item_name:'无关产物', quantity:'55'}]
    const row = mount(FabricSubcontractProgress, {props:{order:{...order, outputs:[output, other], events:[event], other_movements}, output}})
    expect(row.findAll('.axis-values strong')[2]!.text()).toBe('0.3 米')
    expect(row.text()).not.toContain('见流水')
    await row.setProps({order:{...order, outputs:[output, other, {...output, id:'same'}], events:[event], other_movements}})
    expect(row.findAll('.axis-values strong')[2]!.text()).toBe('0.1 米')
    expect(row.text()).toContain('含裁床/台账领用，见流水')
  })

  it.each(['HOLD', 'REJECTED'])('does not mark the last node complete while %s stock remains', quality_status => {
    const rework_batches = [{...raw, output_id:output.id, available:'1', rework_limit:'1', quality_status}]
    const row = mount(FabricSubcontractProgress, {props:{order:{...order, outputs:[full], rework_batches}, output:full}})
    expect(row.text()).toContain('有暂停 / 不合格库存')
    expect(row.findAll('.axis-steps li').map(step => step.attributes('data-state'))).toEqual(['complete', 'complete', 'waiting'])
  })

  it('fully removes the purple branch when no effective rework remains', async () => {
    const row = mount(FabricSubcontractProgress, {props:{order, output}})
    expect(row.find('.axis-branch').exists()).toBe(false)
    await row.setProps({output:{...output, reworked:'30'}})
    expect(row.get('.axis-branch').text()).toBe('退厂返工 30 米')
    await row.setProps({output:{...output, reworked:'0.000000'}})
    expect(row.find('.axis-branch').exists()).toBe(false)
  })
})

describe('fabric subcontract order entry', () => {
  it('preserves decimal yards and excludes other units when creating a binding order', async () => {
    const materials = [...data.materials, { ...data.materials[0]!, id: 'yard-output', revision:7, unit: '码' },
      {...data.materials[0]!, id: 'yard-raw', revision:3, item_code:'COTTON', unit:'码'}]
    const wrapper = mount(FabricSubcontractOrderForm, {props:{data:{...data, materials}, locked:false}})
    const selectors = wrapper.findAll('select')
    expect(wrapper.findAll('.paper-row')).toHaveLength(1)
    await wrapper.get('input[placeholder="按工程纸单填写"]').setValue('GC-001')
    await wrapper.findAll('input[type=date]')[1]!.setValue('2099-03-15')
    await selectors[1]!.setValue('factory')
    expect(selectors[2]!.find('option[value="output"]').exists()).toBe(false)
    await selectors[2]!.setValue('yard-output')
    await wrapper.get('input[inputmode=decimal]').setValue('1000.000001')
    expect(wrapper.get('button[type=submit]').attributes()).toHaveProperty('disabled')
    await wrapper.findAll('.paper-row select')[1]!.setValue('yard-raw')
    await wrapper.findAll('input[inputmode=decimal]')[1]!.setValue('12.25')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')?.[0]).toEqual(['/orders', expect.objectContaining({
      source_no:'GC-001', requirements:[{id:'yard-raw', revision:3, quantity:'12.25'}], processor_id:'factory', outputs:[{ id:'yard-output', revision:7, quantity:'1000.000001' }], inputs:[],
    })])
  })
  it.each(['电绣','丝印'])('keeps the Engineering processor read-only for %s', async process => {
    const wrapper = mount(FabricSubcontractOrderForm, {props:{data, locked:false}})
    await wrapper.get('select').setValue(process)
    expect(wrapper.get('input[value="待工程系统带出"]').attributes()).toHaveProperty('readonly')
    expect(wrapper.get('button[type=submit]').attributes()).toHaveProperty('disabled')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')).toBeUndefined()
  })
})

describe('subcontract delivery and counting', () => {
  const warehouse = { ...data, locations:[{id:'bin', label:'辅料一仓', category:'ACCESSORY', status:'ACTIVE'}] }
  const order: SubOrder = { id:'order', process:'捆条', processor:data.processors[0]!, business_date:'2026-01-01',
    due_date:'2026-11-28', source_no:'ENG', inputs:[], events:[], batches:[], other_movements:[],
    outputs:[{...data.materials[0]!, planned:'1000', delivered:'0', undelivered:'1000', received:'0', uncounted:'0', outstanding:'1000', available:'0'}],
  }
  async function openDelivery() {
    const wrapper = mount(FabricSubcontractActionForm, {props:{data:warehouse, order, stage:'DELIVER', locked:false}})
    await wrapper.get('input[inputmode=decimal]').setValue('600')
    await wrapper.get('input[maxlength="128"]').setValue('SH-1')
    await wrapper.get('input[aria-label="回仓仓位"]').setValue('辅料一仓')
    return wrapper
  }
  it('offers only planned batches that can actually be sent, up to current stock or the remaining plan', async () => {
    const batch = { ...data.materials[0]!, id:'raw', lot:'L1', roll_no:'01', location_id:'bin', location:'布料一仓' }
    const inputs = [{ ...batch, planned:'30', sent:'5.5' }]
    expect(sendableSubcontractInputs(inputs, [])).toEqual([])
    expect(sendableSubcontractInputs(inputs, [{...batch, available:'30'}])[0]?.max).toBe('24.5')
    const wrapper = mount(FabricSubcontractActionForm, {props:{
      data:{ ...warehouse, stock:[{ ...batch, available:'8.25' }] }, order:{ ...order, inputs }, stage:'SEND', locked:false,
    }})
    expect(wrapper.text()).toContain('本次最多 8.25 米')
    await wrapper.get('input[inputmode=decimal]').setValue('8.250001')
    expect(wrapper.get('button[type=submit]').attributes()).toHaveProperty('disabled')
    await wrapper.get('input[inputmode=decimal]').setValue('8.25')
    expect(wrapper.get('button[type=submit]').attributes()).toHaveProperty('disabled')
    await wrapper.get('input[maxlength="128"]').setValue('原料实发-2')
    expect(wrapper.get('button[type=submit]').attributes()).not.toHaveProperty('disabled')
  })
  it('uses the one entered delivery quantity and voucher for a counted delivery', async () => {
    const wrapper = await openDelivery()
    expect(wrapper.findAll('input[inputmode=decimal]')).toHaveLength(1)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')?.[0]).toEqual(['/orders/order/actions', expect.objectContaining({
      kind:'DELIVER_AND_RECEIVE', target_id:'output', quantity:'600', received_quantity:'600', voucher:'SH-1', location_id:'bin',
    })])
  })
  it('submits actual quantity separately and catches excessive counts before posting', async () => {
    const wrapper = await openDelivery()
    await wrapper.get('input[type=checkbox]').setValue(true)
    const actual = wrapper.findAll('input[inputmode=decimal]')[1]!
    await actual.setValue('600.000001')
    expect(wrapper.get('[role=alert]').text()).toContain('超过')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')).toBeUndefined()
    await actual.setValue('590')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')?.[0]?.[1]).toMatchObject({kind:'DELIVER_AND_RECEIVE', quantity:'600', received_quantity:'590'})
  })
  it('records only the delivery when counting is deferred, even after filling a bin', async () => {
    const wrapper = await openDelivery()
    await wrapper.findAll('input[type=radio]')[1]!.setValue()
    expect(wrapper.find('[aria-label="回仓仓位"]').exists()).toBe(false)
    await wrapper.get('form').trigger('submit')
    const body = wrapper.emitted('save')?.[0]?.[1]
    expect(body).toMatchObject({kind:'DELIVER', quantity:'600', voucher:'SH-1', location_id:''})
    expect(body).not.toHaveProperty('received_quantity')
  })
})

describe('subcontract additional input, raw returns and finished rework', () => {
  const input = {...data.materials[0]!, id:'raw', planned:'10', sent:'10', returned:'2', net_sent:'8',
    location:'原料 A', location_id:'raw-bin', lot:'L-1', roll_no:'R-1'}
  const output = {...data.materials[0]!, planned:'10', delivered:'6', received:'6', outstanding:'4',
    undelivered:'4', uncounted:'0', available:'0', reworked:'3'}
  const send = {id:'WJ-send', kind:'SEND' as const, stock_id:'FB-issue', target_id:'raw', business_date:'2026-01-02',
    recorded_at:'', quantity:'10', unit:'米', item_name:input.item_name, actor:'仓管', voided:false, voucher:'发-1',
    batch:input, remaining:'1', returnable:'8'}
  const held = {...input, id:'FB-transferred', output_id:output.id, quality_status:'HOLD', available:'5.0', rework_limit:'5', location:'调入 B'}
  const order: SubOrder = {id:'WW-1', process:'捆条', processor:data.processors[0]!, business_date:'2026-01-01',
    due_date:'2026-02-01', source_no:'', inputs:[input], outputs:[output], batches:[], rework_batches:[held],
    events:[send], other_movements:[]}
  const workspace: SubWorkspace = {...data, orders:[order], stock:[{...input, available:'6'}, {...input, id:'another', available:'1'}],
    locations:[{id:'valid', label:'辅料 A', status:'ACTIVE', category:'ACCESSORY'},
      {id:'disabled', label:'停用仓位', status:'DISABLED', category:'ACCESSORY'},
      {id:'fabric', label:'布料仓位', status:'ACTIVE', category:'FABRIC'}]}
  async function openWorkspace(work = workspace, from = '', attachTo?: HTMLElement) {
    vi.spyOn(subcontractApi, 'workspace').mockResolvedValue(work)
    const router = createRouter({history:createMemoryHistory(), routes:[{path:'/inventory', component:{template:'<div />'}}]})
    await router.push({path:'/inventory', query:{subcontract_id:'WW-1', raw_return_from:from || undefined}})
    const wrapper = mount(FabricSubcontractWorkspace, {attachTo, props:{mode:'orders'}, global:{plugins:[router]}})
    await flushPromises()
    return wrapper
  }
  it('offers available secondary actions in business order and shows gross and net quantities independently', async () => {
    const wrapper = await openWorkspace()
    const bar = wrapper.get('[aria-label=单内操作]')
    expect(bar.get('[data-raw-id="raw"] button').text()).toBe('办理发料')
    expect(bar.get('[aria-label="加工厂送回"] button').text()).toBe('登记到货')
    expect(bar.get('.flow-other button').text()).toBe('手动结单')
    await bar.get('.flow-other summary').trigger('click')
    expect(bar.get('.sub-extra-actions').findAll('button').map(button => button.text())).toEqual(
      ['原料退回','退厂返工','加工厂签收','补录来源'])
    expect(wrapper.text()).toContain('已发 10 米，已退 2 米，净发 8 米')
    expect(bar.get('[data-raw-id="raw"]').text()).toContain('待发2 米')
    expect(wrapper.get('.axis-branch').text()).toBe('退厂返工 3 米')
    expect(bar.find('[aria-label="部门领用"] button').exists()).toBe(false)
    wrapper.unmount()
  })
  it('工程单按料号选卷，跨卷共享净发余量，禁用其他物料及错误单位', async () => {
    const requirement = {...input, id:'mat', planned:'20', net_sent:'8'}
    const work = {...workspace, stock:[{...input, id:'R23', roll_no:'R23', available:'17'},
      {...input, id:'R24', roll_no:'R24', available:'5'}, {...input, id:'wrong', item_code:'OTHER', available:'9'},
      {...input, id:'yards', unit:'码', available:'9'}, {...input, id:'bad', quality_status:'HOLD', available:'7'}],
      orders:[{...order, source_no:'GC-1', requirements:[requirement]}]}
    const wrapper = await openWorkspace(work)
    const save = vi.spyOn(subcontractApi,'save').mockResolvedValue({order_id:order.id})
    expect(wrapper.text()).not.toMatch(/添加原料|增加计划用量/)
    expect(wrapper.get('.sub-flow section').text()).toContain('加工需求')
    await wrapper.get('button[aria-label^="选卷发料"]').trigger('click')
    await flushPromises()
    const form = wrapper.getComponent(FabricSubcontractActionForm)
    const select = form.get('select')
    expect(select.findAll('option').map(o => o.attributes('value'))).toEqual(['','R23','R24'])
    await select.setValue('R24')
    const qty = form.get<HTMLInputElement>('input[inputmode=decimal]')
    expect(qty.element.value).toBe('5')
    await select.setValue('R23')
    expect(qty.element.value).toBe('12')
    await form.get('input[maxlength="128"]').setValue('发-2')
    await qty.setValue('12.000001')
    await form.get('form').trigger('submit')
    expect(save).not.toHaveBeenCalled()
    await qty.setValue('7.5')
    expect(form.text()).toContain('发后还待发 4.5 米')
    await form.get('form').trigger('submit')
    await flushPromises()
    expect(save).toHaveBeenCalledExactlyOnceWith('/orders/WW-1/actions',expect.objectContaining({kind:'SEND',target_id:'R23',quantity:'7.5'}))
    wrapper.unmount()
  })
  it('收齐后即使原计划尚有余量也不能继续发料或换料', async () => {
    const wrapper = await openWorkspace({...workspace,orders:[{...order, outputs:[{...output,outstanding:'0',received:'10',undelivered:'0'}]}]})
    expect(wrapper.get('[aria-label="发原料给加工厂"]').find('button').exists()).toBe(false)
    expect(wrapper.text()).not.toMatch(/添加原料|增加计划用量/)
    wrapper.unmount()
  })
  it('切账承接凭证不提供更正，普通实发仍可更正', async () => {
    const carried = {...send, id:'carry', voucher:'承接', cutover:{import_id:'cutover-1'}}
    const wrapper = await openWorkspace({...workspace, orders:[{...order, events:[carried, send]}]})
    const buttons = wrapper.findAll('button').filter(b => b.text() === '更正')
    expect(buttons).toHaveLength(1)
    expect(buttons[0]!.element.closest('li')?.textContent).toContain(send.voucher)
    wrapper.unmount()
  })
  it('发料超时锁定原单，弹窗内核对沿用同一请求和实发数量', async () => {
    const wrapper = await openWorkspace()
    const save = vi.spyOn(subcontractApi,'save').mockRejectedValueOnce(new Error('timeout')).mockResolvedValue({order_id:order.id})
    await wrapper.get('[data-raw-id="raw"] button').trigger('click')
    await flushPromises()
    const form = wrapper.getComponent(FabricSubcontractActionForm)
    await form.get('input[maxlength="128"]').setValue('发-3')
    await form.get('form').trigger('submit')
    await flushPromises()
    expect(form.get('fieldset').attributes('disabled')).toBeDefined()
    expect(save).toHaveBeenCalledOnce()
    expect(save.mock.calls[0]?.[1]).toMatchObject({kind:'SEND', target_id:'raw', quantity:'2', request_id:expect.any(String)})
    const retry = (form.element as HTMLFormElement).closest('.sub-entry-body')?.querySelector<HTMLButtonElement>('.sub-retry button')
    expect(retry?.textContent).toContain('按原请求核对')
    retry!.click()
    await flushPromises()
    expect(save).toHaveBeenCalledTimes(2)
    expect(save.mock.calls[1]).toEqual(save.mock.calls[0])
    expect(wrapper.findComponent(FabricSubcontractActionForm).exists()).toBe(false)
    wrapper.unmount()
  })
  it('同产物多张到货和多个可领批次分别办理，不能误取首批', async () => {
    const events = ['到货一','到货二'].map(id=>({...send,kind:'DELIVER' as const, id, voucher:id, target_id:output.id, remaining:'1'}))
    const batches = ['甲','乙'].map(id=>({...input, id, location:id, output_id:output.id, available:'2'}))
    const work = {...workspace, orders:[{...order, events, batches, outputs:[{...output,uncounted:'2',available:'4'}]}]}
    const wrapper = await openWorkspace(work)
    await wrapper.get('[aria-label="办理点收 到货二"]').trigger('click')
    await flushPromises()
    const form = wrapper.getComponent(FabricSubcontractActionForm)
    expect(form.props('original')).toBe('到货二')
    expect(form.get('.sub-readback').text()).toContain('到货二')
    form.vm.$emit('cancel')
    await flushPromises()
    await wrapper.get('[aria-label="办理领用 乙 R-1"]').trigger('click')
    await flushPromises()
    expect(wrapper.getComponent(FabricSubcontractActionForm).props('original')).toBe('乙')
    wrapper.unmount()
  })
  it('已结单仍能领用，不可再加料、发料、送回，权限只读时隐藏办理动作', async () => {
    const batch = {...input, id:'returned', output_id:output.id, available:'2'}
    const done = {...order, closure:{...send,kind:'CLOSE' as const}, batches:[batch], outputs:[{...output,available:'2'}]}
    const wrapper = await openWorkspace({...workspace,orders:[done]})
    const bar=wrapper.get('[aria-label="单内操作"]')
    expect(bar.findAll('button').map(b=>b.text())).toEqual(['办理领用','补录来源'])
    wrapper.unmount()
  })
  it('opens a routed raw return on the matching SEND and uses the returnable quantity rather than the unsigned one', async () => {
    const other = {...send, id:'WJ-other', stock_id:'FB-other', voucher:'发-2', remaining:'2', returnable:'3'}
    const wrapper = await openWorkspace({...workspace, orders:[{...order, events:[send, other]}]}, 'FB-other')
    const form = wrapper.getComponent(FabricSubcontractActionForm)
    expect(form.get('h3').text()).toBe('原料退回')
    expect(form.get('select').element.value).toBe('WJ-other')
    expect(form.text()).toContain('本次最多 3 米')
    expect(form.get('input[type=date]').attributes('min')).toBe(other.business_date)
    expect(form.findAll('.warehouse-location-picker datalist option').map(option => option.attributes('value'))).toEqual(['辅料 A'])
    await form.get('input[inputmode=decimal]').setValue('3.01')
    expect(form.text()).toContain('超过该笔实发的可退量')
    await form.get('input[inputmode=decimal]').setValue('3')
    await form.get('input[maxlength="128"]').setValue('RT-2')
    await form.get('[aria-label=回仓仓位]').setValue('辅料 A')
    expect(form.get('button[type=submit]').attributes()).not.toHaveProperty('disabled')
    const sign = mount(FabricSubcontractActionForm, {props:{data:workspace, order, stage:'SIGN', locked:false}})
    expect(sign.text()).toContain('本次最多 1 米')
    wrapper.unmount()
  })
  it('keeps a closed order and read-only accounts out of the three write paths, including direct links', async () => {
    const pendingKey = 'fabric-subcontract:huakang-c:operator:orders'
    sessionStorage.setItem(pendingKey, JSON.stringify({path:'/orders/WW-1/actions',body:{kind:'RAW_RETURN'}}))
    try {
      const readonly = await openWorkspace({...workspace, can_operate:false, can_correct:false}, send.stock_id)
      expect(readonly.find('form').exists()).toBe(false)
      expect(readonly.find('[aria-label=单内操作]').exists()).toBe(false)
      expect(readonly.findAll('button').map(button => button.text())).toEqual(['打印订购单','返回台账'])
      readonly.unmount()
    } finally { sessionStorage.removeItem(pendingKey) }
    const closed = await openWorkspace({...workspace, orders:[{...order, closure:{...send, kind:'CLOSE'}}]}, send.stock_id)
    expect(closed.find('form').exists()).toBe(false)
    expect(closed.get('[role=alert]').text()).toContain('当前不能退回')
    closed.unmount()
  })
  it.each(['ADD_INPUT','SELECT'] as const)('旧入口 %s 无法改写已锁定计划', async stage => {
    const form = mount(FabricSubcontractActionForm, {props:{data:workspace, order, stage, locked:false}})
    await form.get('input[inputmode=decimal]').setValue('1')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')).toBeUndefined()
  })
  it('accepts a held transferred batch only for rework and requires a voucher, reason and quantity within stock', async () => {
    const form = mount(FabricSubcontractActionForm, {props:{data:workspace, order, stage:'REWORK', locked:false}})
    expect(form.text()).toContain('调入 B')
    expect(form.text()).toContain('暂停出库')
    expect(form.get('small').text()).toBe('本次最多 5 米')
    await form.get('input[maxlength="128"]').setValue('RW-1')
    await form.get('input[inputmode=decimal]').setValue('5')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')).toBeUndefined()
    await form.get('input[maxlength="255"]').setValue('色差退修')
    await form.get('input[inputmode=decimal]').setValue('5.000001')
    expect(form.get('button[type=submit]').attributes()).toHaveProperty('disabled')
    await form.get('input[inputmode=decimal]').setValue('5')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')?.[0]?.[1]).toMatchObject({kind:'REWORK', target_id:held.id, quantity:'5', voucher:'RW-1', reason:'色差退修'})
  })
  it('validates the shared receipt allowance and keeps physical stock available for department issue after it is exhausted', async () => {
    const original = {...held, id:'FB-receipt', unit:'码', quality_status:'QUALIFIED', available:'15', rework_limit:'12'}
    const split = {...original, id:'FB-split', available:'6', rework_limit:'4'}
    const counted = {...order, batches:[original, split], rework_batches:[original, split]}
    const form = mount(FabricSubcontractActionForm, {props:{data:workspace, order:counted, stage:'REWORK', locked:false}})
    expect(form.get('small').text()).toBe('现存 15 码 · 最多可退厂 12 码')
    await form.get('input[maxlength="128"]').setValue('RW-2')
    await form.get('input[maxlength="255"]').setValue('返修')
    await form.get('input[inputmode=decimal]').setValue('15')
    expect(form.get('[role=alert]').text()).toContain('盘盈不计入可退厂上限')
    expect(form.get('button[type=submit]').attributes()).toHaveProperty('disabled')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')).toBeUndefined()
    await form.get('select').setValue(split.id)
    expect(form.get('small').text()).toBe('现存 6 码 · 最多可退厂 4 码')
    await form.get('select').setValue(original.id)
    await form.get('input[inputmode=decimal]').setValue('12')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')?.[0]?.[1]).toMatchObject({kind:'REWORK', target_id:original.id, quantity:'12'})

    const issuedOnly = {...original, available:'3', rework_limit:'0'}
    const exhausted = {...counted, batches:[issuedOnly], rework_batches:[]}
    await form.setProps({order:exhausted})
    expect(form.findAll<HTMLOptionElement>('select option').map(option => option.element.value)).toEqual([''])
    expect(form.get('button[type=submit]').attributes()).toHaveProperty('disabled')
    const issue = mount(FabricSubcontractActionForm, {props:{data:workspace, order:exhausted, stage:'ISSUE', locked:false}})
    expect(issue.get('select').element.value).toBe(original.id)
    expect(issue.get('small').text()).toBe('本次最多 3 码')
    await form.setProps({order:counted})
    await form.get('select').setValue(original.id)
    expect(form.get('small').text()).toBe('现存 15 码 · 最多可退厂 12 码')
  })
  it('does not show the current customer as the owner before a carried return', async () => {
    const returned = {...send, id:'R1', target_id:send.id, kind:'CUTOVER_RAW_RETURN' as const, business_date:'2026-01-08'}
    const form = mount(FabricSubcontractActionForm, {props:{data:workspace,
      order:{...order, customer_name:'客户乙', events:[send, returned]}, stage:'DELIVER', locked:false}})
    const day = form.get('input[type=date]')
    await day.setValue('2026-01-07')
    expect(form.get('.sub-customer').text()).not.toContain('客户乙')
    expect(form.get('.sub-customer').text()).toContain('点收日')
    await day.setValue('2026-01-08')
    expect(form.get('.sub-customer').text()).toContain('客户乙')
    form.unmount()
  })
  it('uses the physical return ceiling and submits a new lot for fabric carried in from the old account', async () => {
    const carried = { ...send, returnable: '1', unallocated: '10', cutover: { import_id: 'cutover-1' },
      batch: { id: 'old', item_code: 'RAW', item_name: '原布', unit: '码', material_category: 'FABRIC',
        lot: '', roll_no: '', location: '', location_id: '' }, unit: '码' }
    const form = mount(FabricSubcontractActionForm, { props: { data: workspace, order: { ...order, events: [carried] },
      stage: 'RAW_RETURN', original: carried.id, locked: false },
      global: { stubs: { WarehouseLocationPicker: { template: '<button type="button" @click="$emit(\'update:modelValue\', \'A01\')">选回仓仓位</button>' } } } })
    expect(form.text()).toContain('本次最多 1 码')
    expect(form.text()).toContain('批次 / 缸号')
    await form.findAll('input[maxlength="128"]')[0]!.setValue('原料实际退回')
    await form.findAll('input[maxlength="128"]')[1]!.setValue('M7-RET')
    await form.findAll('button').find(button => button.text() === '选回仓仓位')!.trigger('click')
    await form.get('input[inputmode=decimal]').setValue('2')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')).toBeUndefined()
    await form.get('input[inputmode=decimal]').setValue('1')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')?.[0]?.[1]).toMatchObject({kind:'RAW_RETURN', quantity:'1', lot:'M7-RET', location_id:'A01'})
    form.unmount()
  })

  it.each(['ADD_INPUT','RAW_RETURN','REWORK'] as const)('corrects the entire %s and never sends a partial quantity', async kind => {
    const original = {...send, id:'target', kind, quantity:'3', legacy:kind === 'RAW_RETURN'}
    const form = mount(FabricSubcontractActionForm, {props:{data:workspace, order:{...order, events:[send,original]},
      stage:'VOID', original:original.id, locked:false}})
    expect(form.find('input[inputmode=decimal]').exists()).toBe(false)
    expect(form.text()).toContain('整笔更正')
    await form.get('input[maxlength="128"]').setValue('冲-1')
    await form.get('input[maxlength="255"]').setValue('录错数量')
    await form.get('form').trigger('submit')
    expect(form.emitted('save')?.[0]?.[1]).toMatchObject({kind:'VOID', target_id:original.id, quantity:null})
  })
})
