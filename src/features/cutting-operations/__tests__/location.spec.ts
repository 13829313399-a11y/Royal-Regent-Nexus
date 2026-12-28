vi.mock('../workspaceApi',()=>import('./workspaceFixtures'))
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView, type RouteRecordRaw } from 'vue-router'
import { defineComponent } from 'vue'
import CuttingOrdersPage from '../CuttingOrdersPage.vue'
import CuttingReportingPage from '../CuttingReportingPage.vue'
import CuttingDashboardPage from '../CuttingDashboardPage.vue'
import CuttingCostsPage from '../CuttingCostsPage.vue'
import CuttingLocationNotice from '../CuttingLocationNotice.vue'
import { cuttingApi } from '../api'
import { ordersApi, type CuttingOrder } from '../ordersApi'
import { reportingApi, type ProductionView } from '../reportingApi'
import { CUTTING_WORKSPACES } from '../navigation'
import { readCuttingLocation, cuttingDestination, navigateStockLocation, workbenchReturn, readInventoryOrderView, replaceStockLocation, stockInventoryLocation } from '../location'
import { workspaceApi, type TaskRow } from '../workspaceApi'
vi.mock('../api',async original=>({...await original<typeof import('../api')>(),cuttingApi:{access:vi.fn()}}))
vi.mock('../ordersApi',()=>({ordersApi:{list:vi.fn(),read:vi.fn()}}))
vi.mock('../reportingApi',async original=>({...await original<typeof import('../reportingApi')>(),reportingApi:{read:vi.fn()}}))
const editorStub=defineComponent({setup(_, {expose}){expose({discard:()=>true});return{}},template:'<div />'})
const order:CuttingOrder={line_id:'beyond-page-one',dispatch_id:'d',source_version:1,snapshot:{reference_no:'TARGET-ORDER',product_no:'PRODUCT',status:'active'},received_at:'',needs_receipt:false,
  current:{version:1,actor_id:'a',created_at:'',reason:'',data:{order:{},dispatch_id:'d',bom:null,requisition:null,batches:[],purchase_reconciliation_required:false}}}
const view:ProductionView={line_id:order.line_id,version:1,as_of:'2026-10-15',tasks:[],documents:[],summary:{order_sets:10,completed:0,handed:0,actual_delivery:0,remaining:10,planned:0,plan_difference:0,completed_unhanded:0,day_completed:0,day_handed:0,months:{}}}
let wrapper:VueWrapper
beforeEach(()=>{
  vi.resetAllMocks()
  vi.mocked(cuttingApi.access).mockResolvedValue({enabled:true,schema_ready:true,orders_schema_ready:true,reporting_schema_ready:true,usage_schema_ready:true,permissions:['read','cost_read']})
  vi.mocked(ordersApi.list).mockResolvedValue({data:[],total:0,page:1,page_size:50})
  vi.mocked(ordersApi.read).mockResolvedValue(order)
  vi.mocked(reportingApi.read).mockResolvedValue(view)
})
afterEach(()=>wrapper?.unmount())
async function open(workspace:string, showProductionSummary = false){
  const path='/modules/production/cutting/'+workspace
  const component=workspace==='reporting'?CuttingReportingPage:workspace==='costs'?CuttingCostsPage:CuttingOrdersPage
  const routes:RouteRecordRaw[] = [{path, component, props:{workspace:CUTTING_WORKSPACES.find(w=>w.path===workspace)}},{path:'/modules/production/cutting/dashboard',component:CuttingDashboardPage}]
  if (showProductionSummary) routes.push({path:'/modules/production/cutting/reporting', component:CuttingReportingPage, props:{workspace:undefined}})
  const router=createRouter({history:createMemoryHistory(),routes})
  await router.push(cuttingDestination(order.line_id,'2026-09',workspace));await router.isReady()
  wrapper=mount(RouterView,{global:{plugins:[router],stubs:{CuttingMaterialRequests:editorStub,CuttingMaterialUsage:editorStub,CuttingProductionSummary:!showProductionSummary}}})
  await flushPromises();return router
}
describe('monthly reconciliation destinations',()=>{
  it('opens 生产台账 from planning with the selected order and marks the current view',async()=>{
    const router=await open('planning',true)
    const nav=()=>wrapper.get('nav[aria-label="生产工作台视图"]')
    const daily=nav().findAll('a').find(a=>a.text()==='生产台账')
    expect(daily).toBeDefined()
    await daily!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/reporting')
    expect(router.currentRoute.value.query).toMatchObject({factory:'huakang-c',line_id:order.line_id,month:'2026-09'})
    expect(nav().get('[aria-current="page"]').text()).toBe('生产台账')
    expect(wrapper.get('h1').text()).toBe('生产台账')
  })
  it('keeps the planning summary cutoff, month and original task day when entering daily records',async()=>{
    vi.mocked(ordersApi.read).mockResolvedValue({...order,current:{...order.current!,data:{...order.current!.data,planning:{}}}})
    const router=await open('planning',true)
    vi.mocked(reportingApi.read).mockResolvedValue({...view,as_of:'2026-09-18'})
    await router.push({path:router.currentRoute.value.path,query:{factory:'huakang-c',line_id:order.line_id,month:'2026-09',day:'2026-09-18',task_day:'2026-09-15'}})
    await flushPromises()
    expect(reportingApi.read).toHaveBeenLastCalledWith(order.line_id,'2026-09-18')
    await wrapper.findAll('a').find(a=>a.text()==='进入生产台账查看明细')!.trigger('click');await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({line_id:order.line_id,month:'2026-09',day:'2026-09-18',task_day:'2026-09-15'})
    expect(reportingApi.read).toHaveBeenLastCalledWith(order.line_id,'2026-09-18',1,undefined,undefined)
  })
  it.each(['planning','materials','reporting','costs'])('opens the exact %s order without relying on the first list page',async workspace=>{
    await open(workspace)
    expect(ordersApi.read).toHaveBeenCalledWith(order.line_id);expect(ordersApi.list).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('TARGET-ORDER');expect(wrapper.text()).toContain('核对月份 2026-09')
    expect(wrapper.findAll('a').find(a=>a.text()==='返回该月核对')!.attributes('href')).toContain('month=2026-09')
    if(workspace==='reporting')expect(reportingApi.read).toHaveBeenCalledWith(order.line_id,undefined,1,undefined,undefined)
  })
  it('locates the history page containing a linked production document',async()=>{
    const router=await open('reporting')
    await router.push(cuttingDestination(order.line_id,'2026-09','reporting','report','old-report'));await flushPromises()
    expect(reportingApi.read).toHaveBeenLastCalledWith(order.line_id,undefined,1,undefined,'old-report')
  })
  it('uses the queried task day when opening reporting',async()=>{
    const router=await open('reporting')
    const destination=cuttingDestination(order.line_id,'2026-09','reporting','task','task-1')
    await router.push({...destination,query:{...destination.query,day:'2026-09-18'}});await flushPromises()
    expect(reportingApi.read).toHaveBeenLastCalledWith(order.line_id,'2026-09-18',1,undefined,undefined,'task-1')
  })
  it('opens the same order and summary date from the planning production summary',async()=>{
    vi.mocked(ordersApi.read).mockResolvedValue({ ...order, current: { ...order.current!, data: { ...order.current!.data, planning: {} } } })
    const router = await open('planning', true)
    const link = wrapper.findAll('a').find(a => a.text() === '进入生产台账查看明细')!
    await link.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/reporting')
    expect(ordersApi.read).toHaveBeenLastCalledWith(order.line_id)
    expect(reportingApi.read).toHaveBeenLastCalledWith(order.line_id, view.as_of, 1, undefined, undefined)
    expect(ordersApi.list).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('TARGET-ORDER')
    await wrapper.findAll('a').find(a=>a.text()==='返回该订单排期')!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/planning')
    expect(router.currentRoute.value.query.line_id).toBe(order.line_id)
    expect(wrapper.text()).toContain('TARGET-ORDER')
    expect(ordersApi.list).not.toHaveBeenCalled()
  })
  it('updates the linked cutoff only after a successful refresh without reloading the order',async()=>{
    const router = await open('reporting')
    const target = cuttingDestination(order.line_id, '2026-09', 'reporting', 'report', 'linked-report')
    await router.push({...target, query:{...target.query, day:view.as_of}})
    await flushPromises()
    vi.mocked(ordersApi.read).mockClear()
    vi.mocked(reportingApi.read).mockClear()
    const form = wrapper.get('.report-detail form')
    await form.get('input[type=date]').setValue('2026-10-14')
    expect(router.currentRoute.value.query.day).toBe(view.as_of)
    vi.mocked(reportingApi.read).mockRejectedValueOnce(new Error('offline'))
    await form.trigger('submit')
    await flushPromises()
    expect(router.currentRoute.value.query.day).toBe(view.as_of)
    expect(wrapper.text()).toContain(`截至 ${view.as_of}`)
    vi.mocked(reportingApi.read).mockResolvedValueOnce({...view, as_of:'2026-10-14'})
    await form.trigger('submit')
    await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({line_id:order.line_id, day:'2026-10-14', month:'2026-09', focus_kind:'report', focus_id:'linked-report'})
    expect(reportingApi.read).toHaveBeenLastCalledWith(order.line_id, '2026-10-14', 1, undefined, 'linked-report')
    expect(reportingApi.read).toHaveBeenCalledTimes(2)
    expect(ordersApi.read).not.toHaveBeenCalled()
  })
  it.each([403,404])('separates reporting order lookup failure (%i) from module availability and recovers to the list',async status=>{
    const router = await open('reporting')
    vi.mocked(ordersApi.read).mockRejectedValueOnce({response:{status,data:{detail:'关联订单无法查看'}}})
    const missing = cuttingDestination('missing','', 'reporting')
    await router.push({...missing,query:{...missing.query,day:'2026-10-14',task_day:'2026-10-13'}})
    await flushPromises()
    expect(wrapper.text()).toContain('无法定位关联订单')
    expect(wrapper.text()).toContain('关联订单无法查看')
    expect(wrapper.text()).not.toContain('生产台账尚未启用')
    expect(wrapper.text()).not.toContain('TARGET-ORDER')
    await wrapper.findAll('a').find(a=>a.text()==='返回生产执行')!.trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',day:'2026-10-13'})
    expect(ordersApi.list).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('生产执行')
    expect(wrapper.text()).not.toContain('无法定位关联订单')
  })
  it('ignores an earlier order response after query navigation',async()=>{
    let resolve!:(v:CuttingOrder)=>void
    vi.mocked(ordersApi.read).mockReturnValueOnce(new Promise(r=>resolve=r))
    const router=await open('materials')
    vi.mocked(ordersApi.read).mockResolvedValue({...order,line_id:'new-order',snapshot:{reference_no:'NEW-ORDER'}})
    await router.push(cuttingDestination('new-order','2026-10','materials'));await flushPromises()
    resolve(order);await flushPromises()
    expect(wrapper.text()).toContain('NEW-ORDER');expect(wrapper.text()).not.toContain('TARGET-ORDER')
  })
  it('allows a manual search after opening a linked order',async()=>{
    await open('materials')
    const query=wrapper.get('form.order-filters input')
    await query.setValue('ANOTHER-ORDER')
    await wrapper.get('form.order-filters').trigger('submit');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'ANOTHER-ORDER','','')
    expect(wrapper.text()).not.toContain('TARGET-ORDER')
  })
  it.each([403,404])('clears prior records when the linked order returns %i',async status=>{
    const router=await open('materials')
    vi.mocked(ordersApi.read).mockRejectedValueOnce({response:{status,data:{detail:'关联订单无法查看'}}})
    await router.push(cuttingDestination('unavailable','2026-10','materials'));await flushPromises()
    expect(wrapper.text()).not.toContain('TARGET-ORDER');expect(wrapper.text()).toContain('关联订单无法查看')
  })
  it('does not request cost order data without the independent cost permission',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({enabled:true,schema_ready:true,orders_schema_ready:true,usage_schema_ready:true,permissions:['read']})
    await open('costs');expect(ordersApi.read).not.toHaveBeenCalled();expect(wrapper.text()).toContain('单独授予成本查询权限')
  })
  it('rejects foreign or duplicate order parameters and encodes identifiers',()=>{
    expect(readCuttingLocation({factory:'huaxing',line_id:'line'})).toBeUndefined()
    expect(readCuttingLocation({factory:'huakang-c',line_id:['a','b']})).toBeUndefined()
    expect(readCuttingLocation({factory:'huakang-c',line_id:'line',focus_kind:'unknown',focus_id:'x'})).toEqual({lineId:'line',month:undefined})
  })
  it('opens and highlights a nested original document without opening an edit form',async()=>{
    const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:{template:'<div />'}}]});await router.push('/')
    wrapper=mount(defineComponent({components:{CuttingLocationNotice},template:'<section class="cutting-page"><CuttingLocationNotice :location="{lineId:\'line\',month:\'2026-09\',kind:\'warehouse\',id:\'doc\'}" selected-id="line"/><details><summary>历史</summary><p data-cutting-warehouse="doc">关联原单</p></details></section>'}),{attachTo:document.body,global:{plugins:[router]}})
    await flushPromises()
    expect(wrapper.get('details').element.open).toBe(true)
    expect(wrapper.get('[data-cutting-warehouse]').attributes('data-cutting-focused')).toBe('true')
    expect(wrapper.text()).toContain('已定位关联记录')
    expect(wrapper.find('form').exists()).toBe(false)
  })
})

describe('production workbench return',()=>{
  const dashboard='/modules/production/cutting/dashboard'
  const day='2026-10-15'
  const planning={path:'/modules/production/cutting/planning',component:CuttingOrdersPage,
    props:{workspace:CUTTING_WORKSPACES.find(w=>w.path==='planning')}}
  const reporting={path:'/modules/production/cutting/reporting',component:CuttingReportingPage}
  const task:TaskRow={line_id:order.line_id,task_id:'task-1',task_name:'目标生产任务',order_no:'TARGET-ORDER',customer:'客户',item_no:'PRODUCT',
    execution:'internal',resource_name:'裁床',planned:10,reported:true,has_fact:true,daily_document_id:'original-report',
    order_progress:{completed:25,handed:7,target_sets:100,product_name:'绿色蝴蝶',requested_ship_date:'2026-10-31'},
    day_completed:4,day_handed:1,completed:4,target_sets:10,returned:0,accepted:0,historical:false,reasons:[]}

  it('restores the applied workbench page and filters after an order and its production detail',async()=>{
    const tasks=vi.spyOn(workspaceApi,'tasks').mockImplementation(async ({page})=>({day,stats:{tasks:51,reported:51,unreported:0,planned:51,completed:4,handed:1,abnormal:0,unplanned_facts:0},
      data:page===2?[task]:[],total:51,page:Number(page),page_size:50}))
    const orders=vi.spyOn(workspaceApi,'planning').mockResolvedValue({data:[order],page:1,page_size:50,total:1,stats:{total:1,scheduled:0,unscheduled:1,partial:0,review:0}})
    vi.mocked(cuttingApi.access).mockResolvedValue({enabled:true,schema_ready:true,orders_schema_ready:true,reporting_schema_ready:true,permissions:['read','report_write']})
    vi.mocked(ordersApi.read).mockResolvedValue({...order,current:{...order.current!,data:{...order.current!.data,planning:{}}}})
    const routes:RouteRecordRaw[]=[{path:dashboard,component:CuttingDashboardPage},planning,reporting,
      ...['closing','materials'].map(name=>({path:`/modules/production/cutting/${name}`,component:{template:'<div />'}}))]
    const router=createRouter({history:createMemoryHistory(),routes})
    const filters={factory:'huakang-c',day,task_q:'TARGET',task_execution:'internal',task_scope:'reported',workbench_q:'PRODUCT'}
    try {
      await router.push({path:dashboard,query:filters});await router.isReady()
      wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router]}});await flushPromises()
      await wrapper.findAll('button').find(b=>b.text()==='下一页')!.trigger('click');await flushPromises()
      expect(wrapper.find('nav[aria-label="订单排期汇总"]').exists()).toBe(false)
      expect(orders).not.toHaveBeenCalled()
      const card=wrapper.get('.cutting-task-cards article')
      expect(card.text()).toContain('绿色蝴蝶')
      expect(card.text()).toContain('交期 2026-10-31')
      expect(card.text()).toContain('本任务累计合格 4 / 10 套')
      expect(card.text()).toContain('25 / 100 套')
      expect(card.get('[role=meter]').attributes('aria-valuenow')).toBe('25')
      expect(card.get('.task-figures').text()).toContain('当日合格4 套')
      await wrapper.get('input[name=q]').setValue('unapplied task')
      await card.findAll('button').find(b=>b.text()===task.order_no)!.trigger('click');await flushPromises()
      expect(ordersApi.read).toHaveBeenLastCalledWith(order.line_id)
      expect(router.currentRoute.value.path).toBe(dashboard)
      expect(wrapper.get('dialog.cut-detail').text()).toContain('PRODUCT')
      expect(wrapper.get('input[name=q]').element).toHaveProperty('value','unapplied task')
      await wrapper.findAll('a').find(a=>a.text()==='进入生产台账查看明细')!.trigger('click');await flushPromises()
      expect(router.currentRoute.value.path).toBe(reporting.path)
      expect(router.currentRoute.value.query).toMatchObject({origin_day:day,origin_page:'2',origin_q:'TARGET',origin_order_q:'PRODUCT'})
      await wrapper.findAll('a').find(a=>a.text()==='返回原任务列表')!.trigger('click');await flushPromises()
      expect(router.currentRoute.value.path).toBe(dashboard)
      expect(router.currentRoute.value.query).toEqual({...filters,task_page:'2'})
      expect(tasks).toHaveBeenLastCalledWith({day,q:'TARGET',execution:'internal',scope:'reported',page:2})
      expect(orders).not.toHaveBeenCalled()
      expect(document.activeElement?.id).toBe('cutting-workbench-tasks')
      expect(wrapper.text()).toContain('第 2 页 · 共 51 项')
      const workView = (label:string) => wrapper.get('nav[aria-label="生产工作台视图"]').findAll('a').find(a=>a.text()===label)!
      await workView('生产台账').trigger('click');await flushPromises()
      expect(router.currentRoute.value.query).toMatchObject({origin_day:day,origin_page:'2',origin_q:'TARGET',origin_order_q:'PRODUCT'})
      await workView('生产执行').trigger('click');await flushPromises()
      expect(router.currentRoute.value.query).toEqual({...filters,task_page:'2'})
      expect(document.activeElement?.id).toBe('cutting-workbench-tasks')
    } finally { tasks.mockRestore();orders.mockRestore() }
  })

  it('ignores invalid return links and excludes detail lookup filters from the original task query',()=>{
    expect(workbenchReturn({factory:'huaxing',origin_day:day})).toBeUndefined()
    expect(workbenchReturn({factory:'huakang-c',origin_day:['2026-10-14',day]})).toBeUndefined()
    expect(workbenchReturn({factory:'huakang-c',origin_day:day,origin_page:'0',origin_q:'TARGET',origin_order_q:'PRODUCT',task_q:'edited',day:'2026-10-16',line_id:'other'})?.query)
      .toEqual({factory:'huakang-c',day,task_q:'TARGET',workbench_q:'PRODUCT',task_execution:undefined,task_scope:undefined,task_page:undefined})
  })
})


describe('stock material to order detail',()=>{
  const key='f'.repeat(64)
  const model={key,code:'FAB-001',name:'蓝布',spec:'A',color:'蓝',unit:'米'}
  const path='/modules/production/cutting/materials'
  const day='2026-10-18'

  it('keeps the explicit issue navigation when a stock read finishes during it',async()=>{
    const router=createRouter({history:createMemoryHistory(),routes:[{path,component:defineComponent({template:'<div />'})}]})
    const filters={day,q:'PO-1',execution:'internal',page:2}
    const list=stockInventoryLocation({q:'FAB',page:1},key,filters)
    await router.push(list)
    navigateStockLocation(router,()=>({...list,query:{...list.query,line_id:'one',focus_kind:'issue',focus_id:'receipt-1'}}))
    replaceStockLocation(router,()=>stockInventoryLocation({q:'LATER',page:2},key,filters))
    await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({material:key,stock_q:'FAB',order_q:'PO-1',order_page:'2',
      line_id:'one',focus_kind:'issue',focus_id:'receipt-1'})
  })

  it('opens paged order balances, reads evidence on demand, and returns to the applied stock search',async()=>{
    const stock=vi.spyOn(workspaceApi,'stockInventory').mockResolvedValue({day,page:1,page_size:50,total:1,
      data:[{...model,internal_quantity:'6',outsourced_quantity:'2',total_quantity:'8'}]})
    const balances=vi.spyOn(workspaceApi,'orderStockBalances').mockImplementation(async ({page})=>({day,page:Number(page),page_size:20,total:21,
      material:model,internal_quantity:'6',outsourced_quantity:'2',total_quantity:'8',data:page===1?[
        {line_id:'one',order_no:'PO-1',item_no:'PRODUCT',customer:'客户',received_quantity:'8',remaining_quantity:'5.8',remaining_percent:'72.5',locations:[{execution:'internal',name:'裁床'}]},
        {line_id:'two',order_no:'PO-2',item_no:'PRODUCT',customer:'客户',received_quantity:'2',remaining_quantity:'0',remaining_percent:'0',locations:[]},
      ]:[{line_id:'three',order_no:'PO-3',item_no:'PRODUCT',customer:'客户',received_quantity:'0',remaining_quantity:'0',remaining_percent:null,locations:[]}]}))
    const detail=vi.spyOn(workspaceApi,'inventory').mockResolvedValue({day,page:1,page_size:50,total:0,data:[],units:{},material:model})
    const router=createRouter({history:createMemoryHistory(),routes:[{path,component:CuttingOrdersPage,
      props:{workspace:CUTTING_WORKSPACES.find(workspace=>workspace.path==='materials')}}]})
    try {
      await router.push({path,query:{factory:'huakang-c'}});await router.isReady()
      wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router]}});await flushPromises()
      expect(stock).toHaveBeenLastCalledWith({q:'',page:1})
      expect(balances).toHaveBeenLastCalledWith({day,material:key,q:'',execution:'',page:1})
      expect(router.currentRoute.value.query.material).toBeUndefined()
      expect(wrapper.get('.cutting-order-stock-record').isVisible()).toBe(true)
      expect(detail).not.toHaveBeenCalled()
      await wrapper.get('input[name=stock_material_q]').setValue('FAB')
      wrapper.get<HTMLInputElement>('input[name=stock_material_q]').element.form?.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}))
      await flushPromises()
      const link=wrapper.findAll('a').find(link=>link.text().startsWith('查看订单明细'))!
      link.element.focus()
      await link.trigger('click');await flushPromises()
      expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',view:'orders',day,material:key,stock_q:'FAB'})
      expect(link.attributes('aria-current')).toBe('true')
      expect(wrapper.get('.cutting-stock-card').isVisible()).toBe(true)
      expect(balances).toHaveBeenLastCalledWith({day,material:key,q:'',execution:'',page:1})
      expect(detail).not.toHaveBeenCalled()
      expect(wrapper.get('.cutting-order-stock-header').text()).toContain('FAB-001 · A · 蓝')
      expect(document.activeElement?.textContent).toBe('订单余料')
      const rows=wrapper.findAll('.cutting-order-stock-record')
      expect(rows).toHaveLength(2)
      expect(rows[0].get('progress').attributes('value')).toBe('72.5')
      expect(rows[1].get('progress').attributes('aria-valuetext')).toBe('0%')
      await wrapper.get('input[name=stock_order_q]').setValue('unapplied')
      await rows[0].get('button').trigger('click');await flushPromises()
      expect(detail).toHaveBeenLastCalledWith({view:'orders',line_id:'one',day,material:key,q:'',execution:'',page:1})
      await wrapper.findAll('button').find(button=>button.text()==='下一页')!.trigger('click');await flushPromises()
      expect(balances).toHaveBeenLastCalledWith({day,material:key,q:'',execution:'',page:2})
      expect(router.currentRoute.value.query).toMatchObject({order_page:'2',stock_q:'FAB'})
      expect(wrapper.get('.cutting-order-stock-record').text()).toContain('未签收')
      expect(wrapper.find('progress').exists()).toBe(false)
      await wrapper.get('input[name=stock_material_q]').setValue('NEW')
      await wrapper.get('form[aria-label="查询物料库存"]').trigger('submit');await flushPromises()
      expect(router.currentRoute.value.query).toMatchObject({material:key,day,order_page:'2',stock_q:'NEW'})
      expect(wrapper.get('.cutting-order-stock-record').text()).toContain('PO-3')
      await wrapper.findAll('a').find(link=>link.text().includes('返回库存台账'))!.trigger('click');await flushPromises()
      expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',stock_q:'NEW'})
      expect(stock).toHaveBeenLastCalledWith({q:'NEW',page:1})
      expect(document.activeElement).toBe(wrapper.get<HTMLInputElement>('input[name=stock_material_q]').element)

      await router.push({path,query:{factory:'huakang-c',view:'orders',material:key,stock_q:'NEW'}})
      await flushPromises()
      expect(router.currentRoute.value.query).toMatchObject({material:key,stock_q:'NEW'})
      const latestStock=await stock({q:'NEW',page:1})
      const latestBalances=await balances({material:key,q:'',page:1})
      let finishStock!: (value:typeof latestStock)=>void
      let finishBalances!: (value:typeof latestBalances)=>void
      stock.mockImplementationOnce(()=>new Promise(resolve=>{finishStock=resolve}))
      balances.mockImplementationOnce(()=>new Promise(resolve=>{finishBalances=resolve}))
      await wrapper.get('input[name=stock_material_q]').setValue('BOTH')
      await wrapper.get('input[name=stock_order_q]').setValue('PO-1')
      await wrapper.get('form[aria-label="查询物料库存"]').trigger('submit')
      await wrapper.get('form[aria-label="查询订单余料"]').trigger('submit')
      finishStock(latestStock)
      finishBalances(latestBalances)
      await flushPromises()
      expect(router.currentRoute.value.query).toMatchObject({material:key,stock_q:'BOTH',order_q:'PO-1'})

      await router.push({path,query:{factory:'huakang-c',view:'orders',material:key,day,stock_q:'BOTH'}})
      await flushPromises()
      balances.mockImplementationOnce(()=>new Promise(resolve=>{finishBalances=resolve}))
      await wrapper.get('input[name=stock_order_q]').setValue('ABANDONED')
      await wrapper.get('form[aria-label="查询订单余料"]').trigger('submit')
      await wrapper.findAll('a').find(link=>link.text().includes('返回库存台账'))!.trigger('click')
      await flushPromises()
      finishBalances(latestBalances)
      await flushPromises()
      expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',stock_q:'BOTH'})
      expect(wrapper.get<HTMLInputElement>('input[name=stock_order_q]').element.value).toBe('')

      const tab=(label:string)=>wrapper.findAll('nav[aria-label="物料库存工作视图"] button').find(button=>button.text()===label)!
      await tab('订单领用汇总').trigger('click');await flushPromises()
      const ledgerInput=wrapper.findAll<HTMLInputElement>('input').find(input=>input.isVisible()&&input.attributes('name')==='order_q')!
      await ledgerInput.setValue('保留草稿')
      await tab('收发记录').trigger('click');await flushPromises()
      await tab('订单领用汇总').trigger('click');await flushPromises()
      expect(tab('订单领用汇总').attributes('aria-pressed')).toBe('true')
      expect(ledgerInput.isVisible()).toBe(true)
      expect(ledgerInput.element.value).toBe('保留草稿')
    } finally {stock.mockRestore();balances.mockRestore();detail.mockRestore()}
  })

  it('restores applied stock filters on a fresh issue URL and returns to its original list',async()=>{
    const stock=vi.spyOn(workspaceApi,'stockInventory').mockResolvedValue({day,page:1,page_size:50,total:0,data:[]})
    const balances=vi.spyOn(workspaceApi,'orderStockBalances').mockResolvedValue({day,material:model,data:[{
      line_id:order.line_id,order_no:'TARGET-ORDER',item_no:'PRODUCT',customer:'客户',locations:[],remaining_quantity:'2',received_quantity:'4',remaining_percent:'50',
    }],total:21,page:2,page_size:20,internal_quantity:'0',outsourced_quantity:'2',total_quantity:'2'})
    const router=createRouter({history:createMemoryHistory(),routes:[{path,component:CuttingOrdersPage,
      props:{workspace:CUTTING_WORKSPACES.find(workspace=>workspace.path==='materials')}}]})
    const filters={factory:'huakang-c',view:'orders',day,material:key,stock_q:'FAB',order_q:'TARGET',order_execution:'outsourced',order_page:'2'}
    try {
      await router.push({path,query:{...filters,line_id:order.line_id,focus_kind:'issue',focus_id:'original-issue'}});await router.isReady()
      wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router]}});await flushPromises()
      expect(ordersApi.read).toHaveBeenCalledWith(order.line_id)
      expect(balances).not.toHaveBeenCalled()
      await wrapper.get('a.cutting-stock-return').trigger('click');await flushPromises()
      expect(router.currentRoute.value.query).toEqual(filters)
      expect(balances).toHaveBeenLastCalledWith({q:'TARGET',execution:'outsourced',day,page:2,material:key})
      expect(wrapper.get<HTMLInputElement>('input[name=stock_order_q]').element.value).toBe('TARGET')
      expect(wrapper.get<HTMLSelectElement>('select[name=stock_execution]').element.value).toBe('outsourced')
    } finally {stock.mockRestore();balances.mockRestore()}
  })

  it('rejects duplicate, foreign and malformed material links',()=>{
    expect(readInventoryOrderView({factory:'huakang-c',view:'orders',material:[key,key]})).toBeUndefined()
    expect(readInventoryOrderView({factory:'huakang-c',view:'orders',material:'FAB-001'})).toBeUndefined()
    expect(readInventoryOrderView({factory:'huaxing',view:'orders',material:key})).toBeUndefined()
    expect(readInventoryOrderView({factory:'huakang-c',view:'orders',day,material:key})).toEqual({day,material:key})
  })
})
