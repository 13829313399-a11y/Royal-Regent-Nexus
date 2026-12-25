import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import Dashboard from '../CuttingDashboardPage.vue'
import Orders from '../CuttingOrdersPage.vue'
import Closing from '../CuttingClosingPage.vue'
import Summary from '../CuttingProductionSummary.vue'
import { reportingApi, type ProductionView } from '../reportingApi'
import { cuttingApi, type Access } from '../api'
import { ordersApi, type CuttingOrder } from '../ordersApi'
import { workspaceApi, type PlanningView } from '../workspaceApi'
import { CUTTING_WORKSPACES } from '../navigation'
import { invalidateCuttingWorkspace } from '../workspaceRefresh'
import { advanceAuthenticationGeneration, announceSessionBoundary } from '@/lib/authenticationGeneration'

vi.mock('../api', async original => ({...await original<typeof import('../api')>(), cuttingApi:{access:vi.fn()}}))
vi.mock('../ordersApi', () => ({ordersApi:{read:vi.fn(),list:vi.fn()}}))
vi.mock('../workspaceApi', () => ({businessDay:()=> '2026-11-30',workspaceApi:{planning:vi.fn()}}))
vi.mock('../reportingApi',async original=>({...await original<typeof import('../reportingApi')>(),reportingApi:{read:vi.fn()}}))
const rights:Access={enabled:true,schema_ready:true,orders_schema_ready:true,usage_schema_ready:true,permissions:['read','cost_read']}
const order:CuttingOrder={line_id:'line-1',dispatch_id:'dispatch',source_version:1,received_at:'',needs_receipt:false,
  snapshot:{reference_no:'ORDER-1',product_no:'ITEM'},current:{version:1,actor_id:'a',created_at:'',reason:'',
    data:{order:{},dispatch_id:'dispatch',bom:null,requisition:null,batches:[],purchase_reconciliation_required:false}}}
const planning:PlanningView={data:[order],total:1,page:1,page_size:50,stats:{total:1,scheduled:1,unscheduled:0,partial:0,review:0}}
let wrapper:VueWrapper
const overview=defineComponent({
  emits:['open'],
  setup(_, {expose}){
    const title=ref<HTMLHeadingElement>()
    expose({focusList:()=>title.value?.focus()})
    return {title}
  },
  template:'<div><h2 ref="title" tabindex="-1">订单实际材料费用</h2><slot name="filters"/><button data-open @click="$emit(\'open\',\'line-1\')">查看费用卡明细</button></div>',
})
let allowDiscard=true
const usage=defineComponent({props:['view'],setup(_,{expose}){expose({discard:()=>allowDiscard});return{}},template:'<div data-usage>{{view}}</div>'})
const stubs={CuttingTaskBoard:true,CuttingProductionSummary:true,CuttingCostOverview:overview,CuttingMaterialUsage:usage,
  CuttingLocationNotice:true,CuttingMonthlyOverview:true,CuttingPeriodClosing:true,CuttingSettlement:true,CuttingPayments:true,CuttingCutover:true}
async function open(kind:'dashboard'|'closing',query=''){
  const router=createRouter({history:createMemoryHistory(),routes:[{path:`/${kind}`,component:kind==='dashboard'?Dashboard:Closing,props:{workspace:CUTTING_WORKSPACES.find(w=>w.path===kind)}}]})
  await router.push(`/${kind}${query.startsWith('?')?query:`?factory=huakang-c&month=2026-09${query}`}`);await router.isReady()
  wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router],stubs}});await flushPromises();return router
}
const button=(text:string)=>wrapper.findAll('button').find(x=>x.text()===text)!
function deferred<T>(){let resolve!:(value:T)=>void,reject!:(error:unknown)=>void;const promise=new Promise<T>((r,j)=>{resolve=r;reject=j});return {promise,resolve,reject}}
beforeEach(()=>{
  vi.resetAllMocks();allowDiscard=true
  vi.mocked(cuttingApi.access).mockResolvedValue(rights)
  vi.mocked(ordersApi.list).mockResolvedValue({data:[order],total:1,page:1,page_size:50})
  vi.mocked(ordersApi.read).mockResolvedValue(order)
  vi.mocked(workspaceApi.planning).mockResolvedValue(planning)
})
afterEach(()=>{wrapper?.unmount();vi.restoreAllMocks()})

it.each([false,true])('opens the readiness order with the task date and respects deliberate focus changes (%s)',async moveFocus=>{
  const path='/modules/production/cutting/planning'
  const router=createRouter({history:createMemoryHistory(),routes:[
    {path,component:Orders,props:{workspace:CUTTING_WORKSPACES.find(w=>w.path==='planning')}},
  ]})
  const request=deferred<CuttingOrder>()
  vi.mocked(ordersApi.read).mockReturnValueOnce(request.promise)
  const query={factory:'huakang-c',line_id:'line-1',day:'2026-11-19',month:'2026-11'}
  await router.push({path,query:{...query,plan_action:'readiness'}})
  wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router],stubs:{...stubs,CuttingLocationNotice:false,CuttingPlanningMetrics:true}}})
  await flushPromises()
  const search=wrapper.get<HTMLInputElement>('input[name="order_q"]').element
  if(moveFocus)search.focus()
  request.resolve(order);await flushPromises()
  expect(ordersApi.read).toHaveBeenCalledWith('line-1')
  const heading=wrapper.findAll('h2').find(el=>el.text()==='ORDER-1 · ITEM')!
  expect(document.activeElement).toBe(moveFocus?search:heading.element)
  expect(wrapper.get('time[datetime="2026-11-19"]').element.parentElement?.textContent).toContain('订单 ORDER-1 · 任务业务日期')
  expect(wrapper.text()).not.toContain('返回该月核对')
  expect(wrapper.find('[data-cutting-focused]').exists()).toBe(false)
  await router.push({path,query});await flushPromises()
  expect(wrapper.text()).toContain('返回该月核对')
})

it('opens every workbench total with its matching ledger scope and the last applied search',async()=>{
  const base='/modules/production/cutting'
  const router=createRouter({history:createMemoryHistory(),routes:[
    {path:`${base}/dashboard`,component:Dashboard},
    {path:`${base}/planning`,component:Orders,props:{workspace:CUTTING_WORKSPACES.find(w=>w.path==='planning')}},
  ]})
  await router.push(`${base}/dashboard?factory=huakang-c&day=2026-11-19`);await router.isReady()
  wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router],stubs:{...stubs,CuttingPlanningMetrics:true}}});await flushPromises()
  const keyword=wrapper.get('input[name="workbench_order_q"]')
  await keyword.setValue('ORDER-1')
  await wrapper.get('form').trigger('submit');await flushPromises()
  expect(router.currentRoute.value.query).toMatchObject({schedule_q:'ORDER-1',day:'2026-11-19'})
  await keyword.setValue('尚未查询')
  const links=wrapper.get('nav[aria-label="订单排期汇总"]').findAll('a')
  expect(links).toHaveLength(4)
  for (const [index,bucket] of ['all','scheduled','unscheduled','partial'].entries()) {
    const url=new URL(links[index]!.attributes('href')!,'https://test.invalid')
    expect(url.pathname).toBe(`${base}/planning`)
    expect(Object.fromEntries(url.searchParams)).toEqual({factory:'huakang-c',day:'2026-11-19',schedule_bucket:bucket,schedule_q:'ORDER-1'})
  }
  links[3]!.element.focus()
  links[3]!.element.dispatchEvent(new MouseEvent('click',{detail:0,bubbles:true,cancelable:true}));await flushPromises()
  expect(ordersApi.list).toHaveBeenLastCalledWith(1,'ORDER-1','','',false,'partial')
  expect(document.activeElement?.textContent).toBe('部分排期订单明细')
  router.back();await flushPromises()
  expect(wrapper.get<HTMLInputElement>('input[name="workbench_order_q"]').element.value).toBe('ORDER-1')
  expect(router.currentRoute.value.query.day).toBe('2026-11-19')
  expect(workspaceApi.planning).toHaveBeenLastCalledWith({page:1,q:'ORDER-1'})
  expect(document.activeElement).toBe(wrapper.get('a[data-schedule-bucket="partial"]').element)
  router.forward();await flushPromises()
  expect(document.activeElement?.textContent).not.toBe('部分排期订单明细')
  await wrapper.get('input[name="order_q"]').setValue('ORDER-2')
  await wrapper.get('select[name="plan_status"]').setValue('published')
  await wrapper.get('.order-filters').trigger('submit');await flushPromises()
  await wrapper.get('input[name="order_q"]').setValue('尚未查询')
  const clear=wrapper.findAll('a').find(a=>a.text()==='清除排期范围')!
  clear.element.focus()
  await clear.trigger('click');await flushPromises()
  expect(router.currentRoute.value.query.schedule_bucket).toBeUndefined()
  expect(ordersApi.list).toHaveBeenLastCalledWith(1,'ORDER-2','','published')
  expect(wrapper.text()).toContain('订单总台账')
  expect(document.activeElement?.textContent).toBe('订单总台账')
  await wrapper.get('input[name="order_q"]').setValue('ORDER-3')
  await wrapper.get('.order-filters').trigger('submit');await flushPromises()
  await wrapper.get('input[name="order_q"]').setValue('尚未查询')
  const workbench=wrapper.findAll('a').find(a=>a.text()==='当日任务')!
  expect(Object.fromEntries(new URL(workbench.attributes('href')!,'https://test.invalid').searchParams)).toEqual({
    factory:'huakang-c',day:'2026-11-19',schedule_q:'ORDER-3',
  })
  button('清除全部筛选').element.focus()
  await button('清除全部筛选').trigger('click');await flushPromises()
  expect(ordersApi.list).toHaveBeenLastCalledWith(1,'','','')
  expect(document.activeElement?.textContent).toBe('订单总台账')
})

it('reveals the focused card again when the narrow workbench tasks finish loading',async()=>{
  vi.stubGlobal('matchMedia',()=>({matches:true,addEventListener:vi.fn(),removeEventListener:vi.fn()}))
  const board=defineComponent({emits:['loaded-query'],template:'<div />'})
  const base='/modules/production/cutting'
  const router=createRouter({history:createMemoryHistory(),routes:[
    {path:`${base}/dashboard`,component:Dashboard},
    {path:`${base}/planning`,component:Orders,props:{workspace:CUTTING_WORKSPACES.find(w=>w.path==='planning')}},
  ]})
  try{
    await router.push(`${base}/dashboard?factory=huakang-c&day=2026-11-19`)
    wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router],stubs:{...stubs,CuttingTaskBoard:board}}})
    await flushPromises()
    await wrapper.get('a[data-schedule-bucket="scheduled"]').trigger('click');await flushPromises()
    router.back();await flushPromises()
    const card=wrapper.get<HTMLAnchorElement>('a[data-schedule-bucket="scheduled"]').element
    expect(document.activeElement).toBe(card)
    await new Promise<void>(resolve=>requestAnimationFrame(()=>resolve()))
    const scroll=vi.fn()
    card.scrollIntoView=scroll
    vi.spyOn(card,'getBoundingClientRect').mockReturnValue(new DOMRect(0,innerHeight+10,100,50))
    wrapper.getComponent(board).vm.$emit('loaded-query',{day:'2026-11-19',q:'',execution:'',scope:'daily'})
    await flushPromises()
    await new Promise<void>(resolve=>requestAnimationFrame(()=>resolve()))
    expect(scroll).toHaveBeenCalledOnce()
  }finally{vi.unstubAllGlobals()}
})

it.each(['mouse','moves focus'])('leaves the ledger title unfocused when navigation starts with %s',async mode=>{
  const base='/modules/production/cutting'
  const router=createRouter({history:createMemoryHistory(),routes:[
    {path:`${base}/dashboard`,component:Dashboard},
    {path:`${base}/planning`,component:Orders,props:{workspace:CUTTING_WORKSPACES.find(w=>w.path==='planning')}},
  ]})
  const request=deferred<Awaited<ReturnType<typeof ordersApi.list>>>()
  vi.mocked(ordersApi.list).mockReturnValueOnce(request.promise)
  await router.push(`${base}/dashboard?factory=huakang-c`)
  wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router],stubs:{...stubs,CuttingPlanningMetrics:true}}});await flushPromises()
  const link=wrapper.get<HTMLAnchorElement>('a[href*="schedule_bucket=all"]')
  link.element.focus()
  link.element.dispatchEvent(new MouseEvent('click',{detail:mode==='mouse'?1:0,bubbles:true,cancelable:true}));await flushPromises()
  const control=wrapper.get<HTMLAnchorElement>('a[aria-current="page"]')
  if(mode==='moves focus')control.element.focus()
  request.resolve({...planning});await flushPromises()
  expect(document.activeElement===wrapper.get('.order-ledger h2').element).toBe(false)
  if(mode==='moves focus')expect(document.activeElement).toBe(control.element)
  const backRead=deferred<PlanningView>()
  vi.mocked(workspaceApi.planning).mockReturnValueOnce(backRead.promise)
  router.back();await flushPromises()
  const search=wrapper.get<HTMLInputElement>('input[name="workbench_order_q"]')
  if(mode==='moves focus')search.element.focus()
  backRead.resolve(planning);await flushPromises()
  expect(document.activeElement).toBe(mode==='moves focus'?search.element:wrapper.get('a[data-schedule-bucket="all"]').element)
})

describe('cost details in the monthly workspace',()=>{
  it('returns directly to the same expense list after editor guards, preserving the month and focusing the list',async()=>{
    const router=await open('closing','&view=costs&line_id=line-1&cost_view=issues')
    const back=button('返回费用列表')
    allowDiscard=false;back.element.focus();await back.trigger('click');await flushPromises()
    expect(router.currentRoute.value.query.cost_view).toBe('issues')
    expect(document.activeElement).toBe(back.element)
    allowDiscard=true;await back.trigger('click');await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({month:'2026-09',view:'costs',cost_view:'orders'})
    expect(document.activeElement?.textContent).toBe('订单实际材料费用')
    expect(ordersApi.read).toHaveBeenCalledTimes(1)
  })
  it('blocks changing cost subview while an order-card read is pending',async()=>{
    const router=await open('closing','&view=costs')
    const request=deferred<CuttingOrder>();vi.mocked(ordersApi.read).mockReturnValueOnce(request.promise)
    await wrapper.get('[data-open]').trigger('click');await flushPromises()
    const select=wrapper.get<HTMLSelectElement>('select[name="cost_view"]')
    expect(select.element.disabled).toBe(true)
    await select.setValue('history');await flushPromises()
    request.resolve(order);await flushPromises()
    expect(router.currentRoute.value.query.cost_view).toBe('issues')
    expect(wrapper.get<HTMLSelectElement>('select[name="cost_view"]').element.disabled).toBe(false)
  })
  it.each(['issues','allocation','pending','history','orders'])('restores the order, historical month and %s subview after a full remount',async view=>{
    const router=await open('closing','&view=costs')
    const reads=vi.mocked(cuttingApi.access).mock.calls.length
    const card=wrapper.get<HTMLElement>('[data-open]');card.element.focus();await card.trigger('click');await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({view:'costs',line_id:'line-1',month:'2026-09',cost_view:'issues'})
    expect(cuttingApi.access).toHaveBeenCalledTimes(reads)
    expect(ordersApi.read).toHaveBeenCalledTimes(1)
    expect(wrapper.get<HTMLDetailsElement>('details.cutting-comparison').element.open).toBe(false)
    expect(document.activeElement?.textContent).toBe('当前费用核对订单')
    await wrapper.get('select[name="cost_view"]').setValue(view);await flushPromises()
    expect(router.currentRoute.value.query.cost_view).toBe(view)
    const saved=router.currentRoute.value.fullPath.split('?')[1]!
    wrapper.unmount()
    const restored=await open('closing','?'+saved)
    expect(restored.currentRoute.value.query.month).toBe('2026-09')
    expect(wrapper.findComponent({name:'CuttingCostsPage'}).find('select[name="cost_view"]').element).toHaveProperty('value',view)
    expect(wrapper.find('[data-usage]').text()).toBe(view)
    expect(ordersApi.read).toHaveBeenLastCalledWith('line-1')
  })
  it('keeps an active cost editor mounted while only the presentation query changes',async()=>{
    await open('closing','&view=costs&line_id=line-1&cost_view=issues')
    const editor=wrapper.get('[data-usage]').element
    await wrapper.get('select[name="cost_view"]').setValue('history');await flushPromises()
    expect(wrapper.get('[data-usage]').element).toBe(editor)
    allowDiscard=false
    await wrapper.get('select[name="cost_view"]').setValue('allocation');await flushPromises()
    expect(wrapper.get('[data-usage]').text()).toBe('history')
    expect(wrapper.get<HTMLSelectElement>('select[name="cost_view"]').element.value).toBe('history')
  })
  it('preserves original cost-event identity until a different order is chosen',async()=>{
    const router=await open('closing','&view=costs&line_id=line-1&cost_view=history&focus_kind=cost_event&focus_id=price-v2')
    await wrapper.get('select[name="cost_view"]').setValue('allocation');await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({focus_kind:'cost_event',focus_id:'price-v2'})
    const other={...order,line_id:'line-2',snapshot:{reference_no:'ORDER-2'}}
    vi.mocked(ordersApi.list).mockResolvedValue({data:[other],total:1,page:1,page_size:50})
    await wrapper.findAll('form').at(-1)!.trigger('submit');await flushPromises()
    await button('查看耗用与费用').trigger('click');await flushPromises()
    expect(router.currentRoute.value.query.line_id).toBe('line-2')
    expect(router.currentRoute.value.query.focus_id).toBeUndefined()
  })
  it('does not move focus or scroll to a cost detail after a deliberate focus move during its read',async()=>{
    await open('closing','&view=costs')
    const request=deferred<CuttingOrder>();vi.mocked(ordersApi.read).mockReturnValueOnce(request.promise)
    const card=wrapper.get<HTMLElement>('[data-open]');card.element.focus();await card.trigger('click');await flushPromises()
    const input=wrapper.get<HTMLInputElement>('input[name="order_q"]').element;input.focus()
    request.resolve(order);await flushPromises()
    expect(document.activeElement).toBe(input)
    expect(wrapper.get('[data-usage]').text()).toBe('issues')
  })
})

it.each(['pending','failed'])('retains the cutoff in a production-detail link while the summary is %s',async state=>{
  const request=deferred<ProductionView>();vi.mocked(reportingApi.read).mockReturnValue(request.promise)
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/:pathMatch(.*)*',component:{template:'<div />'}}]})
  await router.push('/');await router.isReady()
  wrapper=mount(Summary,{props:{lineId:'line-1',asOf:'2026-11-19',taskDay:'2026-11-16',month:'2026-11'},global:{plugins:[router]}})
  await flushPromises()
  if(state==='failed'){request.reject(new Error('offline'));await flushPromises()}
  const href=wrapper.get('a').attributes('href')
  expect(href).toContain('day=2026-11-19');expect(href).toContain('task_day=2026-11-16');expect(href).toContain('month=2026-11')
})

describe('workbench shows the same next action as order handling', () => {
  it.each([
    ['ready', '账面足料', '申请领料'],
    ['short', '待确认缺口', '确认采购缺口'],
    ['unknown', '库存待核实', '核实物料库存'],
    [undefined, '待核对用料', '核实物料库存'],
  ] as const)('interprets awaiting_submission with %s coverage', async (state, label, todo) => {
    const row = structuredClone(order)
    row.workflow_status = 'awaiting_submission'
    row.current!.data.bom = { id:'bom' } as NonNullable<typeof row.current>['data']['bom']
    if (state) row.stock_check = {state, lines:[], token:'test'}
    vi.mocked(workspaceApi.planning).mockResolvedValue({ ...planning, data:[row] })
    await open('dashboard')
    expect(wrapper.text()).toContain(label)
    expect(wrapper.get('.cutting-card-todo').text()).toContain(todo)
    expect(wrapper.text()).not.toContain('工程提交物料需求')
  })
})

describe('workbench reads preserve the last successful result separately from a retry target',()=>{
  it('retains cards, stats, applied query and timestamp during failure and waiting, then retries the failed target',async()=>{
    await open('dashboard')
    const time=wrapper.get('time').attributes('datetime')
    const query=wrapper.get('input[name="workbench_order_q"]')
    await query.setValue('FAILED-QUERY');vi.mocked(workspaceApi.planning).mockRejectedValueOnce(new Error('offline'))
    await wrapper.get('form').trigger('submit');await flushPromises()
    expect(wrapper.text()).toContain('刷新失败，仍显示上次结果')
    expect(wrapper.text()).toContain('重试目标：订单／货号 FAILED-QUERY')
    expect(wrapper.text()).toContain('已应用：订单／货号 全部')
    expect(wrapper.text()).toContain('ORDER-1');expect(wrapper.get('time').attributes('datetime')).toBe(time)
    await query.setValue('NOT-QUERIED')
    const request=deferred<PlanningView>();vi.mocked(workspaceApi.planning).mockReturnValueOnce(request.promise)
    const retry=button('按原条件重试订单进度');retry.element.focus();await retry.trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('正在按原条件重试：订单／货号 FAILED-QUERY')
    expect(wrapper.text()).toContain('ORDER-1');expect(wrapper.get('time').attributes('datetime')).toBe(time)
    request.resolve(planning);await flushPromises()
    expect(workspaceApi.planning).toHaveBeenLastCalledWith({page:1,q:'FAILED-QUERY'})
    expect(wrapper.text()).toContain('已应用：订单／货号 FAILED-QUERY')
    expect(wrapper.text()).not.toContain('刷新失败')
    expect(document.activeElement?.textContent).toBe('订单进度')
  })
  it.each(['none','filter','tab','pointer'])('handles failed retry focus without stealing a deliberate %s move',async move=>{
    await open('dashboard')
    vi.mocked(workspaceApi.planning).mockRejectedValueOnce(new Error('offline'))
    await wrapper.get('form').trigger('submit');await flushPromises()
    const request=deferred<PlanningView>();vi.mocked(workspaceApi.planning).mockReturnValueOnce(request.promise)
    const retry=button('按原条件重试订单进度');retry.element.focus();await retry.trigger('click');await flushPromises()
    const input=wrapper.get<HTMLInputElement>('input[name="workbench_order_q"]').element
    if(move==='filter')input.focus()
    if(move==='tab')document.dispatchEvent(new KeyboardEvent('keydown',{key:'Tab',bubbles:true}))
    if(move==='pointer')document.dispatchEvent(new Event('pointerdown',{bubbles:true}))
    request.reject(new Error('still offline'));await flushPromises()
    if(move==='none')expect(document.activeElement).toBe(button('按原条件重试订单进度').element)
    if(move==='filter')expect(document.activeElement).toBe(input)
  })
  it('does not reclaim focus on successful retry after moving to a filter',async()=>{
    await open('dashboard');vi.mocked(workspaceApi.planning).mockRejectedValueOnce(new Error('offline'))
    await wrapper.get('form').trigger('submit');await flushPromises()
    const request=deferred<PlanningView>();vi.mocked(workspaceApi.planning).mockReturnValueOnce(request.promise)
    const retry=button('按原条件重试订单进度');retry.element.focus();await retry.trigger('click')
    const input=wrapper.get<HTMLInputElement>('input[name="workbench_order_q"]').element;input.focus()
    request.resolve(planning);await flushPromises();expect(document.activeElement).toBe(input)
  })
  it.each([401,403])('clears cached rows, timestamp and retry identity when access returns %s',async status=>{
    await open('dashboard');vi.mocked(workspaceApi.planning).mockRejectedValueOnce({response:{status}})
    await wrapper.get('form').trigger('submit');await flushPromises()
    expect(wrapper.text()).not.toContain('ORDER-1');expect(wrapper.find('time').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('按原条件重试订单进度')
  })
  it('discards stale read results and cached data at a session boundary',async()=>{
    await open('dashboard')
    const request=deferred<PlanningView>();vi.mocked(workspaceApi.planning).mockReturnValueOnce(request.promise)
    await wrapper.get('form').trigger('submit');await flushPromises()
    advanceAuthenticationGeneration();announceSessionBoundary();request.resolve(planning);await flushPromises()
    expect(wrapper.text()).not.toContain('ORDER-1');expect(wrapper.find('time').exists()).toBe(false)
  })
  it('ignores an old failed refresh after a newer successful projection',async()=>{
    await open('dashboard')
    const request=deferred<PlanningView>();vi.mocked(workspaceApi.planning).mockReturnValueOnce(request.promise)
    await wrapper.get('form').trigger('submit');await flushPromises()
    invalidateCuttingWorkspace();await flushPromises();request.reject(new Error('late failure'));await flushPromises()
    expect(wrapper.text()).not.toContain('刷新失败');expect(wrapper.text()).toContain('ORDER-1')
  })
})
