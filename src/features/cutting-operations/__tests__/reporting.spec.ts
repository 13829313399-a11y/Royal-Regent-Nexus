vi.mock('../workspaceApi',()=>import('./workspaceFixtures'))
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView, type Router } from 'vue-router'
import { cuttingOperationsRoutes } from '../routes'
import { cuttingApi } from '../api'
import { ordersApi, type CuttingOrder } from '../ordersApi'
import { reportingApi, type ProductionView, type ReportKind, type ReportEvent } from '../reportingApi'
import { workspaceApi, type TaskRow } from '../workspaceApi'

vi.mock('@/components/layout/AccountMenu.vue',()=>({default:{template:'<span />'}}))
vi.mock('../api',async original=>({...await original<typeof import('../api')>(),cuttingApi:{access:vi.fn(),list:vi.fn()}}))
vi.mock('../ordersApi',()=>({ordersApi:{list:vi.fn(),read:vi.fn()}}))
vi.mock('../reportingApi',async original=>({...await original<typeof import('../reportingApi')>(),reportingApi:{read:vi.fn(),corrections:vi.fn(),command:vi.fn(),recover:vi.fn()}}))
const path='/modules/production/cutting/reporting?factory=huakang-c'
const order:CuttingOrder={line_id:'line-1',dispatch_id:'dispatch-1',source_version:1,snapshot:{reference_no:'CUT-1',product_no:'001',customer_name:'合成洋行',status:'active'},received_at:'',needs_receipt:false,
  current:{version:7,actor_id:'a',created_at:'',reason:'接单',data:{order:{},dispatch_id:'dispatch-1',bom:null,requisition:null,batches:[],purchase_reconciliation_required:false}}}
const view:ProductionView={line_id:'line-1',version:7,as_of:'2026-10-10',tasks:[{task_id:'task-1',name:'本厂任务',execution:'internal',mode:null,plan_version:6,target_sets:50,actual_review_pending:false,actual_supply:'2026-10-10',parts:[{code:'P1',name:'前片',pieces_per_set:2},{code:'P2',name:'后片',pieces_per_set:1}],historical:false,balance:null}],documents:[],
  summary:{order_sets:50,completed:0,handed:0,actual_delivery:0,remaining:50,planned:10,plan_difference:-10,completed_unhanded:0,day_completed:0,day_handed:0,months:{}}}
let wrapper:VueWrapper,router:Router
const clone=<T,>(v:T):T=>JSON.parse(JSON.stringify(v))
function button(text:string){const b=wrapper.findAll('button').find(b=>b.text()===text);if(!b)throw Error('Missing '+text);return b}
function field(label:string){const l=wrapper.findAll('label').find(l=>l.text().startsWith(label));if(!l)throw Error('Missing field '+label);return l.find('input,select,textarea')}
async function open(permissions=['read','report_write','report_review','handover_write','return_write','acceptance_write'],data=view,orders=[order],attach=false){
  vi.mocked(cuttingApi.access).mockResolvedValue({enabled:true,schema_ready:true,orders_schema_ready:true,reporting_schema_ready:true,permissions})
  vi.mocked(ordersApi.list).mockResolvedValue({data:orders,page:1,page_size:50,total:orders.length})
  vi.mocked(reportingApi.read).mockResolvedValue(clone(data))
  router=createRouter({history:createMemoryHistory(),routes:[...cuttingOperationsRoutes,{path:'/modules/production',component:{template:'<div>生产部</div>'}}]})
  await router.push(path);await router.isReady();wrapper=mount(RouterView,{global:{plugins:[router]},...(attach?{attachTo:document.body}:{})});await flushPromises()
  expect(wrapper.find('table[aria-label="生产订单"]').exists()).toBe(true)
  expect(wrapper.text()).toContain('生产执行')
  expect(ordersApi.list).toHaveBeenCalledTimes(1)
  expect(wrapper.find('form:has(input[name="day"])').exists()).toBe(false)
  await button('查看记录').trigger('click');await flushPromises()
}
async function form(){await button('填报此任务').trigger('click');await field('本次套数').setValue('10')}
beforeEach(()=>{vi.resetAllMocks();vi.spyOn(window,'confirm').mockReturnValue(false)})
afterEach(()=>{wrapper?.unmount();vi.restoreAllMocks()})

describe('cutting production facts and save protection',()=>{
  it('shows effective pieces without opening history or presenting a draft as posted',async()=>{
    const event = {
      id:'report-event', version:7, document_id:'daily-doc', action:'post', actor_id:'qa', created_at:view.as_of, reason:'原日报',
      data:{
        entry:{task_id:'task-1',plan_version:6,day:view.as_of,mode:'parts',kind:'daily',sets:0,rejected:0,scrap:0,
          parts:[{code:'P1',good:7,rejected:2,scrap:1}],evidence:'原记录',exception_reason:''},
        context:{plan_version:6,dispatch_id:'d',bom_id:'b',bom_version:1,parts:[],task_name:'本厂任务',
          task_target:50,resource_id:'r',resource_name:'本厂',execution:'internal',actual_review_pending:false},
      },
    } satisfies ReportEvent
    const draft:ReportEvent={...event,id:'draft-event',version:8,action:'save',data:{...event.data,
      entry:{...event.data.entry,parts:[{code:'P1',good:99,rejected:0,scrap:0}]}}}
    await open(['read'],{...clone(view),documents:[{document_id:'daily-doc',posted:event,draft,review:null,voided:false,
      history:[draft,event],first_version:7}]})
    const record=wrapper.get('details[data-cutting-report="daily-doc"]')
    const quantity=record.get('[aria-label="原日报裁片数量"]')
    expect(quantity.findAll('td').map(cell=>cell.text())).toEqual(['7 片','2 片','1 片'])
    expect(record.text()).toContain('生效裁片数量')
    expect(record.findAll('button')).toHaveLength(0)
    vi.mocked(reportingApi.corrections).mockResolvedValue({page:1,page_size:20,total:1,data:[{
      event:{...event,reason:'核对前片数量'},original:{...event.data.entry,parts:[{code:'P1',good:5,rejected:2,scrap:1}]},original_version:3,voided:false
    }]})
    await button('更正记录').trigger('click');await flushPromises()
    expect(reportingApi.corrections).toHaveBeenCalledWith('line-1',7,1)
    const log=wrapper.get('dialog [aria-label="更正记录"]').text()
    expect(log).toContain('更正前 V3')
    expect(log).toContain('合格 5')
    expect(log).toContain('更正后 V7')
    expect(log).toContain('核对前片数量')
    await button('生产明细').trigger('click');await flushPromises()
    expect(wrapper.find('dialog [aria-label="更正记录"]').exists()).toBe(false)
  })
  it('keeps applied search and status when inspecting ledger records',async()=>{
    await open()
    await wrapper.get('dialog [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    const reported={...order,production:{reported:true,completed:25,handed:8},
      current:{...order.current!,data:{...order.current!.data,target_sets:50}}}
    const counts={unfinished:6,unreported:5,in_progress:1,awaiting_handover:0,completed:1}
    vi.mocked(ordersApi.list).mockResolvedValue({data:[reported],page:1,page_size:50,total:1,ledger_counts:counts})
    const tabs=wrapper.findAll('[aria-label="订单完成状态"] button')
    expect(tabs[0]!.attributes('aria-pressed')).toBe('true')
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'','','',false,undefined,'unfinished')
    await wrapper.get('[name=order_query]').setValue('CUT')
    const filters=wrapper.findAll('[aria-label="报产状态"] button')
    await filters[2]!.trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'CUT','','',false,undefined,'in_progress')
    expect(filters[1]!.text()).toContain('5')
    expect(wrapper.get('tbody').text()).toContain('25 / 50 套')
    expect(wrapper.get('tbody').text()).toContain('可交接 17 套')
    await button('查看记录').trigger('click');await flushPromises()
    await wrapper.get('dialog [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    expect(filters[2]!.attributes('aria-pressed')).toBe('true')
    await filters[3]!.trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'CUT','','',false,undefined,'awaiting_handover')
    const finished={...reported,production:{reported:true,completed:50,handed:50}}
    vi.mocked(ordersApi.list).mockResolvedValue({data:[finished],page:1,page_size:50,total:1,ledger_counts:counts})
    await tabs[1]!.trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'','','',false,undefined,'completed')
    expect(wrapper.find('[aria-label="报产状态"]').exists()).toBe(false)
    expect(wrapper.get('tbody').text()).toContain('50 / 50 套')
    await button('查看记录').trigger('click');await flushPromises()
    expect(wrapper.get('dialog').text()).toContain('更正记录')
    await wrapper.get('dialog [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    expect(tabs[1]!.attributes('aria-pressed')).toBe('true')
    await wrapper.get('[name=order_query]').setValue('DONE')
    await wrapper.get('form[role=search]').trigger('submit');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'DONE','','',false,undefined,'completed')
    vi.mocked(ordersApi.list).mockResolvedValue({data:[],page:1,page_size:50,total:0,ledger_counts:counts})
    await tabs[0]!.trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'CUT','','',false,undefined,'awaiting_handover')
    expect(wrapper.get('[name=order_query]').element).toHaveProperty('value','CUT')
    await wrapper.findAll('[aria-label="报产状态"] button')[1]!.trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'CUT','','',false,undefined,'unreported')
    expect(wrapper.text()).toContain('当前筛选范围无匹配订单')
  })
  it('keeps the two ledger pages independent and refreshes the saved page on return',async()=>{
    await open()
    await wrapper.get('dialog [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    const tabs=wrapper.findAll('[aria-label="订单完成状态"] button')
    const counts={unfinished:51,unreported:51,in_progress:0,awaiting_handover:0,completed:0}
    const pending={data:[order],page:1,page_size:50,total:51,ledger_counts:counts}
    vi.mocked(ordersApi.list).mockResolvedValueOnce(pending)
      .mockResolvedValueOnce({...pending,page:2})
      .mockResolvedValueOnce({...pending,total:0,data:[]})
      .mockResolvedValueOnce({...pending,page:2})
    await button('刷新').trigger('click');await flushPromises()
    await button('下一页').trigger('click');await flushPromises()
    await tabs[1]!.trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('暂无已完成订单')
    expect(wrapper.find('tbody').exists()).toBe(false)
    await tabs[0]!.trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenLastCalledWith(2,'','','',false,undefined,'unfinished')
    expect(wrapper.text()).toContain('第 2 页 · 共 51 条')
  })
  it('pins a quick correction to its original report beyond page one without opening another daily report',async()=>{
    const original={id:'event-21',version:7,document_id:'doc-21',action:'post' as const,actor_id:'clerk',created_at:'2026-10-10',reason:'原日报',data:{entry:{task_id:'task-1',plan_version:6,day:view.as_of,mode:'sets' as const,kind:'daily' as const,sets:12,rejected:0,scrap:0,parts:[],evidence:'原凭据',exception_reason:''},context:{plan_version:6,dispatch_id:'d',bom_id:'b',bom_version:1,parts:[],task_name:'本厂任务',task_target:50,resource_id:'r',resource_name:'本厂',execution:'internal' as const,actual_review_pending:false}}}
    vi.mocked(cuttingApi.access).mockResolvedValue({enabled:true,schema_ready:true,orders_schema_ready:true,reporting_schema_ready:true,permissions:['read','report_write']})
    vi.mocked(ordersApi.read).mockResolvedValue(order)
    vi.mocked(reportingApi.read).mockResolvedValue({...clone(view),documents:[{document_id:'doc-21',posted:original,draft:null,review:null,voided:false,history:[original],first_version:7}],history_pagination:{page:2,page_size:20,total:21}})
    router=createRouter({history:createMemoryHistory(),routes:cuttingOperationsRoutes})
    await router.push(`${path}&line_id=line-1&day=${view.as_of}&focus_kind=report&focus_id=doc-21&quick_report=1&quick_reported=1`)
    wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router]}});await flushPromises()
    expect(reportingApi.read).toHaveBeenCalledWith('line-1',view.as_of,1,undefined,'doc-21')
    expect(document.querySelector<HTMLInputElement>('[role="dialog"] input[name="sets"]')?.value).toBe('12')
    expect(document.querySelector('[role="dialog"]')?.textContent).toContain('原记录 V7')
    expect(reportingApi.command).not.toHaveBeenCalled()
  },15000)
  async function returnToDashboard() {
    const settled=new Promise<void>(resolve=>{
      const stop=router.afterEach(()=>{stop();resolve()})
    })
    await wrapper.findAll('a').find(link=>link.text()==='返回生产执行')!.trigger('click')
    await settled
    await flushPromises()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/dashboard')
  }
  it('restores the chooser selection and applied cutoff from its saved URL',async()=>{
    await open()
    expect(router.currentRoute.value.query).toMatchObject({line_id:order.line_id,day:view.as_of,task_day:'2026-10-20'})
    expect(reportingApi.read).toHaveBeenCalledTimes(1)
    await button('裁片配套').trigger('click');await flushPromises()
    expect(router.currentRoute.value.query.reporting_view).toBe('parts')
    const saved=router.currentRoute.value.fullPath
    wrapper.unmount()
    vi.mocked(ordersApi.read).mockResolvedValue(order)
    router=createRouter({history:createMemoryHistory(),routes:cuttingOperationsRoutes})
    await router.push(saved);await router.isReady()
    wrapper=mount(RouterView,{global:{plugins:[router]}});await flushPromises()
    expect(ordersApi.read).toHaveBeenCalledWith(order.line_id)
    expect(reportingApi.read).toHaveBeenLastCalledWith(order.line_id,view.as_of,1,undefined,undefined)
    expect(field('统计截至日期').element).toHaveProperty('value',view.as_of)
    expect(button('裁片配套').attributes('aria-pressed')).toBe('true')
    await returnToDashboard()
    expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',day:'2026-10-20'})
    expect(wrapper.text()).toContain('生产执行')
  })
  it('restores the last queried task subpage date separately from the return date and statistics cutoff',async()=>{
    const taskRead=workspaceApi.tasks
    const tasks=vi.spyOn(workspaceApi,'tasks').mockImplementation(async request=>({...await taskRead(request),day:String(request.day)}))
    await open()
    await button('任务查询').trigger('click');await flushPromises()
    const taskForm=wrapper.get('form:has(input[name="day"])')
    await taskForm.get('input[name="day"]').setValue('2026-10-19')
    await taskForm.get('input[name="q"]').setValue('ORDER-APPLIED')
    await taskForm.get('select[name="execution"]').setValue('internal')
    const previousCalls=tasks.mock.calls.length
    await taskForm.trigger('submit');await flushPromises()
    expect(tasks.mock.calls.length).toBe(previousCalls+1)
    await button('待填任务').trigger('click');await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({day:view.as_of,task_day:'2026-10-20',task_query_day:'2026-10-19',
      reporting_view:'tasks',task_q:'ORDER-APPLIED',task_execution:'internal',task_scope:'unreported'})
    await taskForm.get('input[name="day"]').setValue('2026-10-18')
    await taskForm.get('input[name="q"]').setValue('ORDER-FAILED')
    tasks.mockRejectedValueOnce(new Error('offline'))
    await taskForm.trigger('submit');await flushPromises()
    expect(router.currentRoute.value.query.task_query_day).toBe('2026-10-19')
    expect(router.currentRoute.value.query.task_q).toBe('ORDER-APPLIED')
    const saved=router.currentRoute.value.fullPath
    wrapper.unmount()
    vi.mocked(ordersApi.read).mockResolvedValue(order)
    router=createRouter({history:createMemoryHistory(),routes:cuttingOperationsRoutes})
    await router.push(saved);await router.isReady()
    wrapper=mount(RouterView,{global:{plugins:[router]}});await flushPromises()
    expect(wrapper.get('input[name="day"]').element).toHaveProperty('value','2026-10-19')
    expect(wrapper.get('input[name="q"]').element).toHaveProperty('value','ORDER-APPLIED')
    expect(wrapper.get('select[name="execution"]').element).toHaveProperty('value','internal')
    expect(button('待填任务').attributes('aria-pressed')).toBe('true')
    expect(tasks).toHaveBeenLastCalledWith({day:'2026-10-19',q:'ORDER-APPLIED',execution:'internal',scope:'unreported',page:1})
    expect(wrapper.text()).toContain('上次成功查询：2026-10-19')
    await button('裁片配套').trigger('click');await flushPromises()
    expect(field('统计截至日期').element).toHaveProperty('value',view.as_of)
    await returnToDashboard()
    expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',day:'2026-10-20'})
  })
  it('returns an out-of-range chooser page to page one using the applied query',async()=>{
    await open()
    await wrapper.get('dialog.cut-detail [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    expect(wrapper.find('table[aria-label="生产订单"]').exists()).toBe(true)
    const filter=wrapper.get('form:has([name="order_query"])')
    const input=filter.get('input')
    await input.setValue('CUT')
    const first={data:[order],page:1,page_size:50,total:51}
    vi.mocked(ordersApi.list).mockResolvedValueOnce(first)
    await filter.trigger('submit');await flushPromises()
    await input.setValue('未应用')
    vi.mocked(ordersApi.list).mockResolvedValueOnce({data:[],page:2,page_size:50,total:1})
      .mockResolvedValueOnce({...first,total:1})
    await button('下一页').trigger('click');await flushPromises()
    expect(vi.mocked(ordersApi.list).mock.calls.slice(-2)).toEqual([[2,'CUT','','',false,undefined,'unfinished'],[1,'CUT','','',false,undefined,'unfinished']])
    expect(wrapper.text()).toContain('原第 2 页超出范围，已按原条件返回第 1 页')
    expect(wrapper.text()).toContain('第 1 页 · 共 1 条')
    expect(input.element).toHaveProperty('value','未应用')
    await button('查看记录').trigger('click');await flushPromises()
    expect(field('统计截至日期').element).toHaveProperty('value',view.as_of)
  })
  it('retains the successful page on repeated pagination failures and restores keyboard focus',async()=>{
    await open(undefined,view,[order],true)
    await wrapper.get('dialog.cut-detail [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    expect(wrapper.find('table[aria-label="生产订单"]').exists()).toBe(true)
    const filter=wrapper.get('form:has([name="order_query"])'), input=filter.get('input')
    await input.setValue('CUT')
    vi.mocked(ordersApi.list).mockResolvedValueOnce({data:[order],page:1,page_size:50,total:51})
    await filter.trigger('submit');await flushPromises()
    await input.setValue('未提交')
    vi.mocked(ordersApi.list).mockRejectedValueOnce(new Error('离线')).mockRejectedValueOnce(new Error('仍离线'))
    ;(button('下一页').element as HTMLButtonElement).focus()
    await button('下一页').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('当前显示上次成功读取的第 1 页')
    expect(wrapper.text()).toContain('订单／货号 CUT · 第 2 页')
    expect(wrapper.get('.report-order-list').text()).toContain('CUT-1')
    expect(document.activeElement).toBe(button('按原条件重试').element)
    await button('按原条件重试').trigger('click');await flushPromises()
    expect(document.activeElement).toBe(button('按原条件重试').element)
    vi.mocked(ordersApi.list).mockResolvedValueOnce({data:[order],page:2,page_size:50,total:51})
    await button('按原条件重试').trigger('click');await flushPromises()
    expect(vi.mocked(ordersApi.list).mock.calls.slice(-3)).toEqual(Array(3).fill([2,'CUT','','',false,undefined,'unfinished']))
    expect(input.element).toHaveProperty('value','未提交')
    expect(document.activeElement?.textContent).toContain('第 2 页 · 共 51 条')
  })
  it('re-reads the chooser on reopen and separates pending changes from new reporting',async()=>{
    await open()
    const pending=clone(order)
    pending.needs_receipt=true
    pending.source_version=2
    pending.snapshot.quantity='150'
    pending.current!.data.order={version:1,quantity:'120'}
    pending.current!.data.receipt={mode:'automatic',source_version:1,received_at:'2026-11-12T00:32:00Z'}
    vi.mocked(ordersApi.list).mockResolvedValueOnce({data:[pending],page:1,page_size:50,total:1})
    await wrapper.get('dialog.cut-detail [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    await button('刷新').trigger('click');await flushPromises()
    expect(ordersApi.list).toHaveBeenCalledTimes(2)
    expect(wrapper.text()).toContain('变更待确认')
    await button('CUT-1').trigger('click');await flushPromises()
    expect(wrapper.get('dialog').text()).toContain('120 → 150')
    expect(wrapper.text()).toContain('首次下发自动接单 · 业务下发 V1 · 裁床记录 V7')
    expect(wrapper.findAll('a').some(link=>link.text()==='前往排期确认')).toBe(true)
    await wrapper.get('dialog [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    await button('查看原记录').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('请先在生产排期确认新版本')
    expect(wrapper.findAll('button').some(item=>item.text()==='填报此任务')).toBe(false)
  })
  it('keeps the order and active form when switching record views', async () => {
    await open()
    expect(button('查看记录').attributes('aria-current')).toBe('true')
    await form()
    await button('裁片配套').trigger('click');await flushPromises()
    expect(button('裁片配套').attributes('aria-pressed')).toBe('true')
    expect(field('本次套数').element).toHaveProperty('value','10')
    expect(button('查看记录').attributes('aria-current')).toBe('true')
    expect(reportingApi.read).toHaveBeenCalledTimes(1)
    expect(router.currentRoute.value.query.reporting_view).toBe('parts')
    expect(window.confirm).not.toHaveBeenCalled()
  })
  it('uses the successfully applied date for new reports, even after a failed statistics refresh',async()=>{
    await open()
    await field('统计截至日期').setValue('2026-10-09')
    expect(wrapper.text()).toContain('日期尚未应用')
    vi.mocked(reportingApi.read).mockRejectedValueOnce({response:{status:503,data:{detail:'暂时无法读取统计'}}})
    await wrapper.get('form:has([name="statistics_date"])').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('暂时无法读取统计')
    await button('填报此任务').trigger('click')
    expect(field('生产／业务日期').element).toHaveProperty('value','2026-10-10')
    await button('取消编辑').trigger('click')
    vi.mocked(reportingApi.read).mockResolvedValueOnce({...clone(view),as_of:'2026-10-09'})
    await wrapper.get('form:has([name="statistics_date"])').trigger('submit')
    await flushPromises()
    expect(router.currentRoute.value.query.day).toBe('2026-10-09')
    expect(wrapper.text()).not.toContain('日期尚未应用')
    await button('填报此任务').trigger('click')
    expect(field('生产／业务日期').element).toHaveProperty('value','2026-10-09')
  })
  it('starts a different order with its own default statistics date',async()=>{
    const second={...order,line_id:'line-2',snapshot:{...order.snapshot,reference_no:'CUT-2'}}
    await open(undefined,view,[order,second])
    await wrapper.get('dialog.cut-detail [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    expect(wrapper.find('table[aria-label="生产订单"]').exists()).toBe(true)
    await button('查看记录').trigger('click');await flushPromises()
    await field('统计截至日期').setValue('2026-10-09')
    await wrapper.get('dialog.cut-detail [aria-label="关闭窗口"]').trigger('click');await flushPromises()
    vi.mocked(reportingApi.read).mockResolvedValueOnce({...clone(view),line_id:'line-2',as_of:'2026-10-11'})
    await wrapper.findAll('button').filter(b=>b.text()==='查看记录')[1]!.trigger('click');await flushPromises()
    expect(reportingApi.read).toHaveBeenLastCalledWith('line-2',undefined,1,undefined,undefined)
    expect(field('统计截至日期').element).toHaveProperty('value','2026-10-11')
    await button('填报此任务').trigger('click')
    expect(field('生产／业务日期').element).toHaveProperty('value','2026-10-11')
  })
  it.each(['save','recover'])('keeps the applied cutoff and unapplied date after %s',async(operation)=>{
    await open()
    await wrapper.get('form:has([name="statistics_date"])').trigger('submit');await flushPromises()
    await field('统计截至日期').setValue('2026-10-09')
    await form()
    await field('生产／业务日期').setValue('2026-10-08')
    const saved={...clone(view),version:8}
    if(operation==='recover'){
      vi.mocked(reportingApi.command).mockRejectedValueOnce(new Error('timeout'))
      vi.mocked(reportingApi.recover).mockResolvedValue({state:'committed',result:{...saved,as_of:'2026-10-11'}})
      vi.mocked(reportingApi.read).mockResolvedValueOnce(saved)
    }else vi.mocked(reportingApi.command).mockResolvedValueOnce(saved)
    await button('保存草稿').trigger('click');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith('line-1','save',expect.objectContaining({entry:expect.objectContaining({day:'2026-10-08'})}),'2026-10-10')
    if(operation==='recover'){
      await button('核对保存结果／停止未执行操作').trigger('click');await flushPromises()
      expect(reportingApi.read).toHaveBeenLastCalledWith('line-1','2026-10-10',1,undefined,undefined)
    }
    expect(router.currentRoute.value.query.day).toBe('2026-10-10')
    expect(field('统计截至日期').element).toHaveProperty('value','2026-10-09')
    expect(wrapper.text()).toContain('日期尚未应用')
    expect(wrapper.find('form.report-form').exists()).toBe(false)
  })
  it('preserves draft fields across history pages and rejects late history after a successful post',async()=>{
    const first=clone(view);first.history_pagination={page:1,page_size:20,total:45}
    await open(undefined,first);await form()
    let resolve!:(v:ProductionView)=>void
    vi.mocked(reportingApi.read).mockReturnValueOnce(new Promise(r=>resolve=r))
    await button('下一页历史').trigger('click');await flushPromises()
    expect(field('本次套数').element).toHaveProperty('value','10')
    expect(reportingApi.read).toHaveBeenLastCalledWith('line-1',first.as_of,2,7)
    const committed=clone(first);committed.version=8;committed.summary.completed=10
    vi.mocked(reportingApi.command).mockResolvedValue(committed)
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    resolve({...first,history_pagination:{page:2,page_size:20,total:45}});await flushPromises()
    expect(wrapper.text()).toContain('第 1 页 · 共 45')
    expect(wrapper.text()).not.toContain('正在读取生产记录')
    expect(wrapper.text()).toContain('操作已保存')
  })
  it('retains current page and input after a history version conflict',async()=>{
    const data=clone(view);data.history_pagination={page:1,page_size:20,total:45}
    await open(undefined,data);await form()
    vi.mocked(reportingApi.read).mockRejectedValueOnce({response:{status:409,data:{detail:'生产记录已变化，请刷新'}}})
    await button('下一页历史').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('生产记录已变化')
    expect(field('本次套数').element).toHaveProperty('value','10')
    expect(wrapper.text()).toContain('第 1 页 · 共 45')
  })
  it.each([['return_write','return'],['acceptance_write','accept']] as const)('limits %s to its own external flow and selects it by default',async(permission,kind)=>{
    const data=clone(view);data.tasks[0]!.execution='outsourced'
    await open(['read',permission],data)
    await button('填报此任务').trigger('click')
    expect(field('业务类型').findAll('option').map(o=>o.attributes('value'))).toEqual([kind])
    expect(field('业务类型').element).toHaveProperty('value',kind)
    await field(kind==='accept'?'验收合格套数':'本次套数').setValue('5')
    await field('现场依据').setValue('外发凭据');await field('本次提交').setValue('独立岗位登记')
    vi.mocked(reportingApi.command).mockResolvedValue(data)
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith('line-1','post',expect.objectContaining({entry:expect.objectContaining({kind,sets:5})}),'2026-10-10')
  })
  it.each(['return_write','acceptance_write'])('does not offer internal tasks to a %s-only operator',async permission=>{
    await open(['read',permission])
    expect(wrapper.findAll('button').some(b=>b.text()==='填报此任务')).toBe(false)
  })
  it.each([['return_write','return'],['acceptance_write','accept']] as const)('gates historical corrections, void and draft discard by %s',async(permission,kind)=>{
    const data=clone(view),t=data.tasks[0]!;t.execution='outsourced';t.historical=true
    t.settlement_context={plan_version:3,dispatch_id:'old',bom_id:'bom',bom_version:2,parts:t.parts,task_name:t.name,task_target:50,resource_id:'r',resource_name:'外厂',execution:'outsourced',actual_review_pending:false}
    data.documents=(['return','accept'] as ReportKind[]).map((k,i)=>{
      const event:ReportEvent={id:k,version:i+1,document_id:k,action:'post',actor_id:'old-user',created_at:'',reason:'历史记录',data:{context:t.settlement_context!,entry:{task_id:t.task_id,plan_version:3,day:'2026-10-10',mode:'sets',kind:k,sets:5,rejected:0,scrap:0,parts:[],evidence:'原凭据',exception_reason:''}}}
      return {document_id:k,posted:event,draft:{...event,action:'save'},review:null,voided:false,history:[event],first_version:i+1}
    })
    await open(['read',permission],data)
    const own=wrapper.get(`[data-cutting-report="${kind}"]`),other=wrapper.get(`[data-cutting-report="${kind==='return'?'accept':'return'}"]`)
    expect(own.findAll('button').map(b=>b.text())).toEqual(['编辑／更正','放弃草稿','作废'])
    expect(other.findAll('button')).toHaveLength(0)
    await button('办理历史余额').trigger('click')
    expect(field('业务类型').element).toHaveProperty('value',kind)
    await button('取消编辑').trigger('click')
    await own.findAll('button')[0]!.trigger('click')
    await field(kind==='accept'?'验收合格套数':'本次套数').setValue('4')
    await field('本次提交').setValue('更正凭据')
    vi.mocked(reportingApi.command).mockResolvedValue(data)
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith('line-1','post',expect.objectContaining({document_id:kind,entry:expect.objectContaining({kind,sets:4,plan_version:3})}),'2026-10-10')
  })
  it('keeps an unsaved report when query navigation to a monthly target is rejected',async()=>{
    await open();await form()
    await router.push(path+'&line_id=another-order&month=2026-09&focus_kind=task&focus_id=other')
    await flushPromises()
    expect(window.confirm).toHaveBeenCalled()
    expect(router.currentRoute.value.query).toMatchObject({line_id:order.line_id,day:view.as_of})
    expect((field('本次套数').element as HTMLInputElement).value).toBe('10')
    expect(reportingApi.read).toHaveBeenCalledTimes(1)
  })
  it('posts complete sets immediately without a supervisor approval action',async()=>{
    await open();await form();vi.mocked(reportingApi.command).mockResolvedValue(clone(view))
    expect(wrapper.findAll('form.report-form textarea')).toHaveLength(0)
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith('line-1','post',expect.objectContaining({expected_version:7,entry:expect.objectContaining({sets:10,mode:'sets',kind:'daily'})}),'2026-10-10')
    expect(wrapper.text()).toContain('操作已保存')
  })
  it('keeps optional notes on verified output separate from overproduction reasons',async()=>{
    await open();await form()
    await button('添加备注').trigger('click')
    await field('备注（选填）').setValue('一组')
    vi.mocked(reportingApi.command).mockResolvedValue(clone(view))
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(vi.mocked(reportingApi.command).mock.calls[0]?.[2]).toMatchObject({reason:'',entry:{evidence:'一组',exception_reason:''}})
  })
  it('sends part quantities without pretending they are sets',async()=>{
    await open();await form();await field('报数方式').setValue('parts')
    await wrapper.get('[aria-label="P1合格片数"]').setValue('19');await wrapper.get('[aria-label="P2合格片数"]').setValue('12')
    vi.mocked(reportingApi.command).mockResolvedValue(clone(view));await button('保存草稿').trigger('click');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith('line-1','save',expect.objectContaining({entry:expect.objectContaining({sets:0,mode:'parts',parts:[{code:'P1',good:19,rejected:0,scrap:0},{code:'P2',good:12,rejected:0,scrap:0}]})}),'2026-10-10')
  })
  it('validates a pasted batch before applying it to the current parts form',async()=>{
    await open()
    await button('填报此任务').trigger('click')
    await field('报数方式').setValue('parts')
    const controls=wrapper.findAll('input, select, textarea').map(({element})=>element as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement)
    expect(controls.length).toBeGreaterThan(6)
    expect(controls.every(control=>control.id && control.name && (control.labels?.length || control.getAttribute('aria-label')))).toBe(true)
    expect(new Set(controls.map(control=>control.id)).size).toBe(controls.length)
    const good=wrapper.get('[aria-label="P1合格片数"]')
    expect(good.attributes('name')).toBe('part_good_P1')
    await good.setValue('7')
    await field('粘贴裁片明细').setValue('P1\t19\t0\t0\nP1\t12\t0\t0')
    await button('校验并预览').trigger('click')
    expect(wrapper.text()).toContain('第 2 行部件编码「P1」重复')
    expect(button('保存草稿').attributes('disabled')).toBeDefined()
    expect(good.element).toHaveProperty('value','7')
    await field('粘贴裁片明细').setValue('部件编码\t合格新增片数\t不良片数\t报废片数\r\nP2\t12\t1\t0')
    await button('校验并预览').trigger('click')
    expect(wrapper.get('[aria-label="裁片粘贴预览"]').text()).toContain('P21210')
    await field('生产／业务日期').setValue('2026-10-09')
    expect(wrapper.find('[aria-label="裁片粘贴预览"]').exists()).toBe(false)
    await button('校验并预览').trigger('click')
    await button('应用到当前填报').trigger('click')
    expect(wrapper.get('[aria-label="P2合格片数"]').element).toHaveProperty('value','12')
    expect(good.element).toHaveProperty('value','7')
    expect(button('保存草稿').attributes('disabled')).toBeUndefined()
    expect(reportingApi.command).not.toHaveBeenCalled()
  })
  it('protects a dirty form from route changes and discard',async()=>{
    await open();await form();await button('取消编辑').trigger('click');expect(wrapper.find('form.report-form').exists()).toBe(true)
    const selectedPath=router.currentRoute.value.fullPath
    await router.push('/modules/production?factory=huakang-c');expect(router.currentRoute.value.fullPath).toBe(selectedPath)
    const e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);expect(e.defaultPrevented).toBe(true)
    vi.mocked(window.confirm).mockReturnValue(true);await button('取消编辑').trigger('click');expect(wrapper.find('form.report-form').exists()).toBe(false)
  })
  it.each([401,403,409])('retains unknown results through retry rejection %s',async status=>{
    await open();await form();vi.mocked(reportingApi.command).mockRejectedValueOnce(new Error('timeout')).mockRejectedValueOnce({response:{status}}).mockResolvedValueOnce(clone(view))
    const selectedPath=router.currentRoute.value.fullPath
    await wrapper.get('form.report-form').trigger('submit');await flushPromises();const original=vi.mocked(reportingApi.command).mock.calls[0]
    await button('重试原操作').trigger('click');await flushPromises();await router.push('/modules/production?factory=huakang-c');expect(router.currentRoute.value.fullPath).toBe(selectedPath)
    await button('重试原操作').trigger('click');await flushPromises();expect(vi.mocked(reportingApi.command).mock.calls[2]).toEqual(original)
  })
  it('restores editing after initial 401 followed by definitive business rejection',async()=>{
    await open();await form();vi.mocked(reportingApi.command).mockRejectedValueOnce({response:{status:401}}).mockRejectedValueOnce({response:{status:422,data:{detail:'数量须核对'}}})
    await wrapper.get('form.report-form').trigger('submit');await flushPromises();expect(wrapper.find('form.report-form').exists()).toBe(false)
    await button('重试原操作').trigger('click');await flushPromises();expect(wrapper.find('form.report-form').exists()).toBe(true)
    expect(field('本次套数').element).toHaveProperty('value','10');expect(wrapper.text()).toContain('数量须核对')
  })
  it('fences an unexecuted operation and retains editable draft',async()=>{
    await open();await form();vi.mocked(reportingApi.command).mockRejectedValueOnce(new Error('timeout'))
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    vi.mocked(reportingApi.recover).mockResolvedValue({state:'abandoned'});await button('核对保存结果／停止未执行操作').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('已确认原操作未执行');expect(field('本次套数').element).toHaveProperty('value','10')
  })
  it('keeps read-only users away from write controls',async()=>{
    await open(['read']);expect(wrapper.get('.report-totals').text()).toContain('未完成');expect(wrapper.findAll('button').some(b=>b.text()==='填报此任务')).toBe(false)
  })
  it('shows the authenticated sender and pending receipt, requiring a fresh correction reason',async()=>{
    const data=clone(view)
    data.tasks[0]!.mode='sets'
    const sent:ReportEvent={
      id:'event-1',document_id:'handover-1',action:'post',actor_id:'operator',created_at:view.as_of,version:7,reason:'交接下道',
      data:{
        sent_by:{username:'operator',name:'裁床员'},handover_status:'pending_receipt',
        entry:{task_id:'task-1',plan_version:6,day:view.as_of,mode:'sets',kind:'handover',sets:6,rejected:0,scrap:0,
          parts:[],evidence:'',exception_reason:'包装已补',handover_exception:true},
        context:{plan_version:6,dispatch_id:'d',bom_id:'b',bom_version:1,parts:[],task_name:'本厂任务',
          task_target:50,resource_id:'r',resource_name:'本厂',execution:'internal',actual_review_pending:false},
      },
    }
    data.documents=[{document_id:sent.document_id,posted:sent,draft:null,review:null,voided:false,history:[sent],first_version:7}]
    await open(['read','handover_write'],data)
    expect(wrapper.text()).toContain('待签收')
    expect(wrapper.text()).toContain('裁床员（operator）')
    await button('编辑／更正').trigger('click')
    expect(wrapper.find('[name=evidence]').exists()).toBe(false)
    await wrapper.get('form.report-form').trigger('submit')
    expect(reportingApi.command).not.toHaveBeenCalled()
    await field('更正原因').setValue('复点后少一套')
    await field('本次套数').setValue('5')
    vi.mocked(reportingApi.command).mockResolvedValue(data)
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith(order.line_id,'post',expect.objectContaining({
      reason:'复点后少一套',entry:expect.objectContaining({kind:'handover',sets:5,exception_reason:'包装已补'})
    }),view.as_of)
  })
  it('uses frozen historical context for remaining handover',async()=>{
    const data=clone(view),t=data.tasks[0]!;t.historical=true;t.mode='sets';t.settlement_context={plan_version:3,dispatch_id:'old',bom_id:'bom',bom_version:2,parts:t.parts,task_name:t.name,task_target:50,resource_id:'r',resource_name:'本厂',execution:'internal',actual_review_pending:false}
    await open(undefined,data);await button('办理历史余额').trigger('click');expect(field('业务类型').element).toHaveProperty('value','handover')
    expect(field('业务类型').findAll('option').some(o=>o.attributes('value')==='daily')).toBe(false)
    await field('本次套数').setValue('3')
    vi.mocked(reportingApi.command).mockResolvedValue(data);await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith('line-1','post',expect.objectContaining({entry:expect.objectContaining({kind:'handover',plan_version:3})}),'2026-10-10')
  })
  it('ignores a late order response after a newer selection',async()=>{
    await open();let resolve!: (data:ProductionView)=>void
    vi.mocked(reportingApi.read).mockReturnValueOnce(new Promise(r=>{resolve=r})).mockResolvedValueOnce({...clone(view),version:99})
    await button('查看记录').trigger('click');await button('查看记录').trigger('click');await flushPromises();resolve({...clone(view),version:8});await flushPromises()
    await form();vi.mocked(reportingApi.command).mockResolvedValue(clone(view));await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith('line-1','post',expect.objectContaining({expected_version:99}),'2026-10-10')
  })
  it('shows frozen part identity when a source re-receipt clears the current BOM',async()=>{
    const data=clone(view),t=data.tasks[0]!;t.mode='parts'
    t.settlement_context={plan_version:3,dispatch_id:'old',bom_id:'bom',bom_version:2,parts:clone(t.parts),task_name:t.name,task_target:50,resource_id:'r',resource_name:'原裁剪车间',execution:'internal',actual_review_pending:false}
    t.parts=[]
    await open(undefined,data)
    expect(wrapper.text()).toContain('以下实绩余额归属：原裁剪车间')
    expect(wrapper.text()).toContain('前片余 0 片')
    expect(wrapper.text()).toContain('冻结 BOM V2')
  })
})

describe('workbench task dialogs',()=>{
  async function dashboard(permissions:string[],changes:Partial<TaskRow>={},data=clone(view),planDay=view.as_of){
    const row:TaskRow={line_id:order.line_id,order_no:'CUT-1',item_no:'001',customer:'合成洋行',task_id:'task-1',task_name:'本厂任务',
      resource_name:'裁床一组',execution:'internal',planned:10,reported:false,has_fact:false,day_completed:0,day_handed:0,completed:0,
      target_sets:50,returned:0,accepted:0,historical:false,reasons:[],...changes}
    vi.mocked(cuttingApi.access).mockResolvedValue({enabled:true,schema_ready:true,orders_schema_ready:true,reporting_schema_ready:true,permissions:['read',...permissions]})
    vi.mocked(ordersApi.read).mockResolvedValue(order)
    vi.mocked(reportingApi.read).mockResolvedValue(data)
    vi.mocked(reportingApi.command).mockResolvedValue(data)
    vi.spyOn(workspaceApi,'tasks').mockResolvedValue({day:planDay,data:[row],total:1,page:1,page_size:50,
      orders:[{line_id:row.line_id,order_no:row.order_no,item_no:row.item_no,customer:row.customer,target_sets:row.target_sets,
        completed:row.completed,product_name:'红色',started_on:null,task_rows:[row],has_bom:true,scheduled:true,stale:false,needs_receipt:false,reconciliation:false}],stats:{
      tasks:1,reported:0,unreported:1,planned:10,completed:0,handed:0,abnormal:row.reasons.length,unplanned_facts:0}})
    router=createRouter({history:createMemoryHistory(),routes:cuttingOperationsRoutes})
    await router.push(path.replace('/reporting','/dashboard')+'&day='+planDay);await router.isReady()
    wrapper=mount(RouterView,{attachTo:document.body,global:{plugins:[router]}})
    await flushPromises()
  }
  async function handle(label:string){
    const before=router.currentRoute.value.fullPath
    await button(label).trigger('click');await flushPromises()
    expect(router.currentRoute.value.fullPath).toBe(before)
    expect(wrapper.findAll('dialog.cut-detail')).toHaveLength(1)
    expect(wrapper.get('dialog.cut-detail').text()).toContain('CUT-1')
    expect(wrapper.find('[name=report_kind]').exists()).toBe(false)
  }
  async function post(kind:ReportKind,sets:number){
    if(kind!=='daily'&&kind!=='handover'){
      await field('现场依据').setValue('现场已核对')
      await field('本次提交').setValue('按任务提交')
    }
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith(order.line_id,'post',expect.objectContaining({
      expected_version:7,entry:expect.objectContaining({kind,task_id:'task-1',day:view.as_of,sets})
    }),view.as_of)
    expect(wrapper.find('dialog.cut-detail').exists()).toBe(false)
    expect(wrapper.text()).toContain(kind==='handover'?'已发出，待下道签收':'已提交生效')
  }
  it('posts missing output in place using the queried day, with no handover permission',async()=>{
    await dashboard(['report_write'],{reasons:['已结束业务日未填报']})
    expect(wrapper.findAll('button').some(b=>/^交接 \d+ 套$/.test(b.text()))).toBe(false)
    await wrapper.get('input[name=q]').setValue('未查询')
    await handle('补填日报')
    expect(field('生产／业务日期').attributes('readonly')).toBeDefined()
    await field('本次套数').setValue('7')
    await post('daily',7)
    expect(wrapper.get('input[name=q]').element).toHaveProperty('value','未查询')
  })
  it('offers the next planned task on the actual workday and keeps the business day pinned',async()=>{
    const data=clone(view)
    data.tasks[0]!.actual_supply='2026-10-12'
    await dashboard(['report_write'],{planned:0,next_plan_day:'2026-10-12'},data)
    await button('生产订单').trigger('click');await flushPromises()
    expect(workspaceApi.tasks).toHaveBeenLastCalledWith(expect.objectContaining({scope:'production_orders',day:view.as_of}))
    await handle('填报产量')
    expect(wrapper.get('dialog.cut-detail').text()).toContain('下次计划 2026-10-12')
    expect(field('生产／业务日期').element).toHaveProperty('value',view.as_of)
    await field('本次套数').setValue('20')
    expect(wrapper.get('form.report-form').text()).toContain('提前供数')
    expect(wrapper.findAll('form.report-form textarea')).toHaveLength(0)
    await post('daily',20)
    expect(vi.mocked(reportingApi.command).mock.calls[0]?.[2]).toMatchObject({reason:'',entry:{evidence:'',exception_reason:''}})
  })
  it('requires only one explanation above the cumulative target even with early supply',async()=>{
    const data=clone(view)
    Object.assign(data.tasks[0]!,{reported_sets:40,actual_supply:'2026-10-12'})
    await dashboard(['report_write'],{},data)
    await handle('填报产量')
    await field('本次套数').setValue('10')
    expect(wrapper.find('form.report-form textarea').exists()).toBe(false)
    await field('本次套数').setValue('15')
    const report=wrapper.get('form.report-form')
    expect(report.text()).toContain('超出目标 5 套')
    expect(report.findAll('textarea')).toHaveLength(1)
    await field('异常说明').setValue('追加裁剪')
    await field('本次套数').setValue('10')
    expect(field('备注（选填）').element).toHaveProperty('value','追加裁剪')
    await field('本次套数').setValue('15')
    await field('异常说明').setValue('   ')
    await report.trigger('submit');await flushPromises()
    expect(reportingApi.command).not.toHaveBeenCalled()
    await field('异常说明').setValue('追加裁剪')
    await post('daily',15)
    expect(vi.mocked(reportingApi.command).mock.calls[0]?.[2].entry?.exception_reason).toBe('追加裁剪')
  })
  it('replaces the original quantity and requires a new reason, using the original supply basis',async()=>{
    const data=clone(view), t=data.tasks[0]!
    Object.assign(t,{reported_sets:42,actual_review_pending:true,actual_supply:null})
    const original:ReportEvent={id:'ev',version:7,document_id:'original',action:'post',actor_id:'clerk',created_at:'',reason:'原日报',
      data:{entry:{task_id:t.task_id,plan_version:6,day:view.as_of,mode:'sets',kind:'daily',sets:12,rejected:0,scrap:0,parts:[],evidence:'原凭据',exception_reason:''},
        context:{plan_version:6,dispatch_id:'d',bom_id:'b',bom_version:1,parts:[],task_name:t.name,task_target:50,resource_id:'r',resource_name:'本厂',execution:'internal',actual_review_pending:false,actual_supply:'2026-10-09'}}}
    data.documents=[{document_id:'original',posted:original,draft:null,review:null,voided:false,history:[original],first_version:7}]
    await dashboard(['report_write'],{planned:0,reported:true,daily_document_id:'original'},data)
    expect(wrapper.text()).not.toContain('计划外与历史实绩')
    for(const tab of ['生产订单','已填报']){
      await button(tab).trigger('click');await flushPromises()
      expect(wrapper.text()).not.toContain('更正日报')
      expect(wrapper.findAll('a').filter(a=>a.text()==='查看台账')).toHaveLength(1)
    }
    expect(wrapper.text()).toContain('计划外报产')
    await wrapper.findAll('a').find(a=>a.text()==='查看台账')!.trigger('click');await flushPromises()
    expect(router.currentRoute.value.path).toMatch(/\/reporting$/)
    expect(router.currentRoute.value.query).toMatchObject({focus_kind:'report',focus_id:'original',origin_scope:'reported',day:view.as_of})
    expect(router.currentRoute.value.query.quick_report).toBeUndefined()
    expect(wrapper.get('details[data-cutting-report=original]').attributes('open')).toBeDefined()
    expect(wrapper.find('form.report-form').exists()).toBe(false)
    await button('编辑／更正').trigger('click');await flushPromises()
    await field('本次套数').setValue('20')
    expect(field('更正原因').element).toHaveProperty('value','')
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).not.toHaveBeenCalled()
    await field('本次套数').setValue('21')
    expect(wrapper.get('form.report-form').text()).toContain('超出目标 1 套')
    await field('更正及异常说明').setValue('核对后补记')
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith(order.line_id,'post',expect.objectContaining({
      document_id:'original',expected_version:7,entry:expect.objectContaining({kind:'daily',day:view.as_of,sets:21})
    }),view.as_of)
    expect(vi.mocked(reportingApi.command).mock.calls[0]?.[2]).toMatchObject({reason:'核对后补记',entry:{evidence:'原凭据',exception_reason:'核对后补记'}})
  })
  it('queries published production orders and clears cards when no published schedule matches',async()=>{
    await dashboard(['report_write'])
    const result=await workspaceApi.tasks({})
    await button('生产订单').trigger('click');await flushPromises()
    expect(wrapper.findAll('.work-order')).toHaveLength(1)
    expect(wrapper.get('.work-order').text()).toContain('CUT-1')
    vi.mocked(workspaceApi.tasks).mockResolvedValue({...result,orders:[],data:[],total:0})
    const input=wrapper.get('input[name=q]')
    await input.setValue('UNSCHEDULED')
    await input.element.closest('form')!.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true}))
    await flushPromises()
    expect(workspaceApi.tasks).toHaveBeenLastCalledWith(expect.objectContaining({scope:'production_orders',q:'UNSCHEDULED',page:1}))
    expect(wrapper.find('.work-order').exists()).toBe(false)
    expect(wrapper.text()).toContain('暂无已发布排期的生产订单')
    expect(reportingApi.command).not.toHaveBeenCalled()
  })
  it('posts early output on the actual date and preserves the future plan',async()=>{
    const current=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())
    const data={...clone(view),as_of:current}
    await dashboard(['report_write'],{},data,'2099-01-01')
    await handle('填报产量')
    const actual=wrapper.get('input[name=actual_day]')
    expect(actual.element).toHaveProperty('value',current)
    expect(actual.attributes('max')).toBe(current)
    expect(reportingApi.read).toHaveBeenCalledWith(order.line_id,current,1,undefined,undefined,'task-1')
    vi.mocked(reportingApi.read).mockResolvedValue(clone(view))
    await actual.setValue(view.as_of);await flushPromises()
    await field('本次套数').setValue('50')
    await post('daily',50)
    expect(router.currentRoute.value.query.day).toBe('2099-01-01')
  })
  it('hands over early completion with the actual balance instead of the future date',async()=>{
    const current=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date())
    const data={...clone(view),as_of:current}
    data.tasks[0]!.mode='sets'
    data.tasks[0]!.balance={completed:50,handed:0} as NonNullable<ProductionView['tasks'][number]['balance']>
    await dashboard(['handover_write'],{finished_early:true,completed:50},data,'2099-01-01')
    await handle('交接 50 套')
    expect(wrapper.text()).toContain('可交接 50 套')
    await button('全部交接').trigger('click')
    expect(wrapper.find('[name=evidence]').exists()).toBe(false)
    expect(wrapper.text()).toContain('确认交接 50 套')
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith(order.line_id,'post',expect.objectContaining({
      entry:expect.objectContaining({kind:'handover',day:current,sets:50})
    }),current)
  })
  it('prefills the outstanding balance and permits partial dispatch without evidence', async()=>{
    const data=clone(view)
    data.tasks[0]!.mode='sets'
    data.tasks[0]!.balance={completed:12,handed:5} as NonNullable<ProductionView['tasks'][number]['balance']>
    await dashboard(['handover_write'],{completed:12,handed:5},data)
    expect(wrapper.text()).not.toContain('填报产量')
    await handle('交接 7 套')
    expect(wrapper.text()).toContain('可交接 7 套')
    expect(field('本次套数').element).toHaveProperty('value','7')
    expect(wrapper.find('[name=reason]').exists()).toBe(false)
    await field('本次套数').setValue('4')
    await post('handover',4)
  })
  it('locates the original draft on the missing date instead of a later daily or handover document',async()=>{
    const draft={id:'event-21',version:7,document_id:'doc-21',action:'save' as const,actor_id:'clerk',created_at:'2026-10-10',reason:'原日报',data:{entry:{task_id:'task-1',plan_version:6,day:view.as_of,mode:'sets' as const,kind:'daily' as const,sets:12,rejected:0,scrap:0,parts:[],evidence:'原凭据',exception_reason:''},context:{plan_version:6,dispatch_id:'d',bom_id:'b',bom_version:1,parts:[],task_name:'本厂任务',task_target:50,resource_id:'r',resource_name:'本厂',execution:'internal' as const,actual_review_pending:false}}}
    const data={...clone(view),daily_document_id:'doc-21',documents:[{document_id:'doc-21',posted:null,draft,review:null,voided:false,history:[draft],first_version:7}],history_pagination:{page:2,page_size:20,total:21}}
    await dashboard(['report_write'],{reported:true,daily_document_id:'later',handover_draft_id:'later-handover',reasons:['已结束业务日未填报'],missing_day:view.as_of},data,'2026-10-12')
    await handle('补填 '+view.as_of)
    expect(reportingApi.read).toHaveBeenCalledWith(order.line_id,view.as_of,1,undefined,undefined,'task-1')
    expect(wrapper.get('dialog').text()).not.toContain('当日无排期')
    expect(field('本次套数').element).toHaveProperty('value','12')
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenCalledWith(order.line_id,'post',expect.objectContaining({document_id:'doc-21'}),view.as_of)
  })
  it('offers handover after a valid report without automatically transferring it',async()=>{
    await dashboard(['report_write','handover_write'])
    expect(wrapper.findAll('button').some(b=>/^交接 \d+ 套$/.test(b.text()))).toBe(false)
    const data=clone(view)
    data.tasks[0]!.mode='sets'
    data.tasks[0]!.balance={completed:12,handed:5} as NonNullable<ProductionView['tasks'][number]['balance']>
    vi.mocked(reportingApi.command).mockResolvedValue(data)
    await handle('填报产量')
    await field('本次套数').setValue('7')
    await post('daily',7)
    expect(reportingApi.command).toHaveBeenCalledTimes(1)
    vi.mocked(reportingApi.read).mockResolvedValue(data)
    await handle('立即交接 7 套')
    expect(field('本次套数').element).toHaveProperty('value','7')
    await wrapper.get('[name=handover_exception]').setValue(true)
    await wrapper.get('form.report-form').trigger('submit')
    expect(wrapper.text()).toContain('请填写异常原因')
    expect(reportingApi.command).toHaveBeenCalledTimes(1)
    await wrapper.get('[name=exception_reason]').setValue('外包装破损')
    await wrapper.get('form.report-form').trigger('submit');await flushPromises()
    expect(reportingApi.command).toHaveBeenLastCalledWith(order.line_id,'post',expect.objectContaining({
      entry:expect.objectContaining({kind:'handover',handover_exception:true,exception_reason:'外包装破损'})
    }),view.as_of)
  })
  it('opens acceptance directly when the same user has both external roles',async()=>{
    const data=clone(view)
    data.tasks[0]!.execution='outsourced'
    data.tasks[0]!.mode='sets'
    data.tasks[0]!.balance={returned:10,accepted:2,rejected:1} as NonNullable<ProductionView['tasks'][number]['balance']>
    await dashboard(['acceptance_write','return_write'],{execution:'outsourced',reasons:['外发收回待验收']},data)
    await handle('处理外发验收')
    expect(wrapper.text()).toContain('待验收 7 套')
    await field('验收合格套数').setValue('6')
    await post('accept',6)
  })
  it('refuses to replace a reported day when its original document cannot be found',async()=>{
    await dashboard(['report_write'],{reported:true,daily_document_id:'doc-on-page-9'})
    await wrapper.findAll('a').find(a=>a.text()==='查看台账')!.trigger('click');await flushPromises()
    expect(reportingApi.read).toHaveBeenCalledWith(order.line_id,view.as_of,1,undefined,'doc-on-page-9')
    expect(wrapper.text()).toContain('关联记录尚未显示')
    expect(wrapper.find('form.report-form').exists()).toBe(false)
    expect(reportingApi.command).not.toHaveBeenCalled()
  })
  it('opens a legacy unplanned link as reported on page one and keeps read-only access',async()=>{
    await dashboard([],{planned:0,reported:true,daily_document_id:'posted-before-plan'})
    const legacy=router.currentRoute.value.path+'?factory=huakang-c&day='+view.as_of+'&task_scope=history&task_q=CUT-1&task_execution=internal'
    await router.push(legacy);await flushPromises()
    expect(workspaceApi.tasks).toHaveBeenLastCalledWith(expect.objectContaining({day:view.as_of,q:'CUT-1',execution:'internal',scope:'reported',page:1}))
    expect(router.currentRoute.value.query.task_scope).toBe('reported')
    expect(button('已填报').attributes('aria-pressed')).toBe('true')
    expect(wrapper.text()).not.toContain('更正日报')
    expect(wrapper.text()).not.toContain('填报产量')
    expect(wrapper.findAll('a').find(a=>a.text()==='查看台账')?.attributes('href')).toContain('focus_id=posted-before-plan')
  })
  it('cannot lock the first reporting mode with a premature handover draft',async()=>{
    await dashboard(['handover_write'],{completed:1})
    await handle('交接 1 套')
    expect(wrapper.text()).toContain('请先提交产量')
    expect(wrapper.find('form.report-form').exists()).toBe(false)
    expect(reportingApi.command).not.toHaveBeenCalled()
  })
  it('reviews a changed plan on the dashboard without creating a new report',async()=>{
    await dashboard(['report_write','plan_write'],{historical:true,reasons:['计划依据已变更']})
    expect(wrapper.findAll('button').some(b=>b.text()==='填报产量')).toBe(false)
    await button('复核计划').trigger('click');await flushPromises()
    expect(router.currentRoute.value.path).toBe('/modules/production/cutting/dashboard')
    expect(ordersApi.read).toHaveBeenCalledWith(order.line_id)
    expect(wrapper.get('dialog.cut-detail').text()).toContain('CUT-1')
    expect(reportingApi.command).not.toHaveBeenCalled()
  })
  it('keeps unsaved production input on cancel until confirmed',async()=>{
    await dashboard(['report_write'])
    await handle('填报产量')
    await field('本次套数').setValue('3')
    await button('取消编辑').trigger('click')
    expect(field('本次套数').element).toHaveProperty('value','3')
    vi.mocked(window.confirm).mockReturnValue(true)
    await button('取消编辑').trigger('click')
    expect(wrapper.find('dialog.cut-detail').exists()).toBe(false)
    expect(reportingApi.command).not.toHaveBeenCalled()
  })
})
