vi.mock('../workspaceApi',()=>import('./workspaceFixtures'))
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import CuttingClosingPage from '../CuttingClosingPage.vue'
import { CUTTING_WORKSPACES } from '../navigation'
import { cuttingApi, type Access } from '../api'
import { ordersApi, type CuttingOrder } from '../ordersApi'
import { closingApi, type ClosingPreview } from '../closingApi'
import { settlementApi, type FeeRecord } from '../settlementApi'
import { paymentApi, type PaymentRecord } from '../paymentApi'
import { periodApi } from '../periodApi'
import type { PeriodRecord } from '../periodApi'
import { workspaceApi } from '../workspaceApi'
vi.mock('../periodApi',()=>({periodApi:{read:vi.fn()}}))
vi.mock('../api',async original=>({...await original<typeof import('../api')>(),cuttingApi:{access:vi.fn()}}))
vi.mock('../ordersApi',()=>({ordersApi:{list:vi.fn(),read:vi.fn()}}))
vi.mock('../closingApi',()=>({closingApi:{read:vi.fn()}}))
vi.mock('../settlementApi',()=>({settlementApi:{read:vi.fn()}}))
vi.mock('../paymentApi',()=>({paymentApi:{read:vi.fn()}}))
const rights:Access={enabled:true,schema_ready:true,orders_schema_ready:true,reporting_schema_ready:true,usage_schema_ready:true,permissions:['read','cost_read']}
const order:CuttingOrder={line_id:'line',dispatch_id:'d',source_version:1,snapshot:{reference_no:'ORDER-1',product_no:'P1',customer_name:'合成客户'},received_at:'',needs_receipt:false,current:{version:1,actor_id:'a',created_at:'',reason:'',data:{order:{},dispatch_id:'d',bom:null,requisition:null,batches:[],purchase_reconciliation_required:false}}}
const snapshot:ClosingPreview={line_id:'line',month:'2026-10',start:'2026-10-01',end:'2026-10-31',through:'2026-10-15',generated_at:'2026-10-15T12:00:00+08:00',state:'preview',partial:true,basis:{order_version:1,plan_version:2,usage_revision:3,warehouse_revision:4},production:[],materials:[],issues:[],production_documents:[],usage_documents:[],warehouse_documents:[],costs:{CNY:{normal:'16.25',loss:'2.00'}},pending_pricing:0,wip_status:'not_frozen',current_allocation_review:[]}
let wrapper:VueWrapper
const button=(text:string)=>wrapper.findAll('button').find(b=>b.text()===text)!
const overviewForm=()=>wrapper.findAll('form').find(form=>form.findAll('button').some(item=>item.text()==='查询订单'))!
async function open(path='/',attachTo?:HTMLElement){const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:CuttingClosingPage,props:{workspace:CUTTING_WORKSPACES.find(w=>w.path==='closing')}},{path:'/away',component:{template:'<div>其他工作区</div>'}}]});await router.push(path);await router.isReady();wrapper=mount(RouterView,{attachTo,global:{plugins:[router]}});await flushPromises();return router}
beforeEach(()=>{vi.resetAllMocks();vi.mocked(cuttingApi.access).mockResolvedValue(rights);vi.mocked(ordersApi.list).mockResolvedValue({data:[order],total:1,page:1,page_size:50});vi.mocked(closingApi.read).mockResolvedValue(snapshot)})
afterEach(()=>{wrapper?.unmount();vi.restoreAllMocks()})
describe('P4a monthly reconciliation',()=>{
  it('keeps the selected frozen period month, view and event when opening a detail and remounting',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true})
    const history:PeriodRecord['history']=[3,10].map(version=>({id:`event-${version}`,month:'2026-09',version,action:'lock',actor:'复核',actor_id:'reviewer',date:'2026-10-01',reason:'合成依据'}))
    vi.mocked(periodApi.read).mockImplementation(async (month,eventId)=>({month,revision:10,state:'locked',selected_state:'locked',event_id:eventId??'event-10',data:null,history,locked_months:[month]}))
    const router=await open('/?factory=huakang-c&view=exports&month=2026-09')
    wrapper.findComponent({name:'CuttingMonthlyOverview'}).vm.$emit('open','period','2026-09','','event-3')
    await flushPromises()
    expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',view:'period',month:'2026-09',event_id:'event-3'})
    expect(wrapper.text()).toContain('所选版本 V3 · 当前最新版本 V10')
    expect(wrapper.text()).toContain('历史已失效冻结版本，仅供追溯')
    const path=router.currentRoute.value.fullPath;wrapper.unmount();const restored=await open(path)
    expect(periodApi.read).toHaveBeenLastCalledWith('2026-09','event-3')
    expect(button('内部月结').attributes('aria-pressed')).toBe('true')
    await button('读取当前最新版').trigger('click');await flushPromises()
    expect(restored.currentRoute.value.query.event_id).toBe('event-10')
    expect(wrapper.text()).toContain('当前有效冻结版本')
  })
  it('restores the month from an older month-only link rather than reading the current month',async()=>{
    await open('/?factory=huakang-c&month=2026-09')
    expect(button('月结总览').attributes('aria-pressed')).toBe('true')
    expect(wrapper.findComponent({name:'CuttingMonthlyOverview'}).props('month')).toBe('2026-09')
  })
  it('restores exports and its applied month after a remount, without applying search input',async()=>{
    const router=await open('/?factory=huakang-c&view=exports&month=2026-09')
    expect(button('冻结报表').attributes('aria-pressed')).toBe('true')
    const monthly=wrapper.findComponent({name:'CuttingMonthlyOverview'})
    await overviewForm().get('input[name=order_q]').setValue('尚未查询')
    await monthly.get('input[name=month]').setValue('2026-08');await flushPromises()
    expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',view:'exports',month:'2026-08'})
    expect(ordersApi.list).toHaveBeenCalledTimes(1)
    expect(overviewForm().get<HTMLInputElement>('input[name=order_q]').element.value).toBe('尚未查询')
    const path=router.currentRoute.value.fullPath;wrapper.unmount();await open(path)
    expect(button('冻结报表').attributes('aria-pressed')).toBe('true')
    expect(wrapper.findComponent({name:'CuttingMonthlyOverview'}).props('month')).toBe('2026-08')
    expect(ordersApi.list).toHaveBeenLastCalledWith(1,'')
  })
  it('does not persist a failed or late monthly query as the applied export month',async()=>{
    const router=await open('/?factory=huakang-c&view=exports&month=2026-09')
    let finish!:(value:Awaited<ReturnType<typeof workspaceApi.monthly>>)=>void
    const spy=vi.spyOn(workspaceApi,'monthly').mockImplementationOnce(()=>new Promise(r=>finish=r)).mockRejectedValueOnce(new Error('offline'))
    const monthly=wrapper.findComponent({name:'CuttingMonthlyOverview'})
    await monthly.get('input[name=month]').setValue('2026-08');await flushPromises()
    await monthly.get('input[name=month]').setValue('2026-07');await flushPromises()
    finish({month:'2026-08',domains:[],frozen:[]});await flushPromises()
    expect(router.currentRoute.value.query.month).toBe('2026-09')
    expect(monthly.text()).toContain('请求未完成，请检查连接后重试')
    spy.mockRestore()
  })
  it('keeps a hidden reason during presentation updates while external navigation still asks',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true})
    vi.mocked(periodApi.read).mockImplementation(async month=>({month,revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]}))
    const router=await open('/?factory=huakang-c&view=period&month=2026-09')
    const reason=wrapper.findComponent({name:'CuttingPeriodClosing'}).get('input[name=reason]')
    await reason.setValue('九月尚未保存的核对原因')
    const confirm=vi.spyOn(window,'confirm').mockReturnValue(false)
    await button('冻结报表').trigger('click');await flushPromises()
    expect(router.currentRoute.value.query.view).toBe('exports')
    expect(confirm).not.toHaveBeenCalled()
    expect((reason.element as HTMLInputElement).value).toBe('九月尚未保存的核对原因')
    await router.push('/?factory=huakang-c&view=exports&month=2026-08');await flushPromises()
    expect(confirm).toHaveBeenCalled()
    expect(router.currentRoute.value.query.month).toBe('2026-09')
    expect((reason.element as HTMLInputElement).value).toBe('九月尚未保存的核对原因')
  })
  it('keeps the independently loaded frozen list when a live order lookup fails',async()=>{
    vi.spyOn(workspaceApi,'monthly').mockResolvedValue({month:'2026-09',domains:[],frozen:[
      {kind:'period',event_id:'locked-v3',document_id:'period',version:3,month:'2026-09',valid:true,actor:'验收',date:'2026-10-01'},
    ]})
    await open('/?factory=huakang-c&month=2026-09')
    expect(wrapper.text()).toContain('内部月结 · V3')
    vi.mocked(ordersApi.list).mockRejectedValueOnce(new Error('offline'))
    await overviewForm().trigger('submit');await flushPromises()
    expect(wrapper.text()).toContain('内部月结 · V3')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="核对月份"]').element.value).toBe('2026-09')
    vi.mocked(ordersApi.list).mockRejectedValueOnce({response:{status:403}})
    await overviewForm().trigger('submit');await flushPromises()
    expect(wrapper.text()).not.toContain('内部月结 · V3')
  })
  it('gives all mounted monthly controls unique IDs, stable names and accessible labels',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true,settlements_schema_ready:true,payments_schema_ready:true,permissions:['read','cost_read','settlement_read','payment_read']})
    await open()
    const fields=wrapper.findAll<HTMLInputElement|HTMLSelectElement|HTMLTextAreaElement>('input,select,textarea')
    expect(fields.length).toBeGreaterThanOrEqual(9)
    expect(wrapper.findAll('input[aria-label="核对月份"]')).toHaveLength(1)
    expect(new Set(fields.map(f=>f.element.id)).size).toBe(fields.length)
    for(const field of fields){
      expect(field.attributes('name')).toBeTruthy()
      expect(field.element.id).toBeTruthy()
      expect(field.attributes('aria-label')||wrapper.findAll('label').some(l=>l.attributes('for')===field.element.id)).toBeTruthy()
    }
  })
  it.each(['period','settlement','payment'] as const)('retains the interrupted historical %s target through overview refresh and ignores late completion',async kind=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true,settlements_schema_ready:true,payments_schema_ready:true,permissions:['read','cost_read','settlement_read','payment_read']})
    const api=kind==='period'?periodApi:kind==='settlement'?settlementApi:paymentApi
    const value=kind==='period'?{month:'2026-09',revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]}:kind==='settlement'?{revision:0,document_id:null,state:'open',selected_state:'open',event_id:null,statements:[],data:null,history:[],price_history:[]}:{month:'2026-09',revision:0,rows:[],totals:[],documents:[],document_id:null,state:'open',selected_state:'open',event_id:null,data:null,history:[],replacements:[]}
    let completeOld!:(value:never)=>void,completeRetry!:(value:never)=>void
    vi.mocked(api.read).mockImplementationOnce(()=>new Promise<never>(resolve=>completeOld=resolve))
    await open(`/?factory=huakang-c&view=${kind}&month=2026-09&document_id=original-doc&event_id=original-event`)
    const retry=kind==='period'?'重试原月结记录':kind==='settlement'?'重试原结算记录':'重试原付款记录'
    const tab=kind==='period'?'内部月结':kind==='settlement'?'外发对账与结算':'付款与核销'
    await button('月结总览').trigger('click');await overviewForm().trigger('submit');await flushPromises()
    await button(tab).trigger('click');await flushPromises()
    expect(button(retry).attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).toContain('历史版本：original-event')
    if(kind!=='period')expect(wrapper.text()).toContain('单据编号：original-doc')
    vi.mocked(api.read).mockImplementationOnce(()=>new Promise<never>(resolve=>completeRetry=resolve))
    await button(retry).trigger('click');await flushPromises()
    expect(api.read).toHaveBeenLastCalledWith(...(kind==='period'?['2026-09','original-event']:['2026-09','original-doc','original-event']))
    completeOld(value as never);await flushPromises()
    expect(button(retry).attributes('disabled')).toBeDefined()
    completeRetry(value as never);await flushPromises()
    expect(button(retry)).toBeUndefined()
  })
  it.each([503,403])('preserves historical retry only for transient parent failures (status=%s)',async status=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true})
    let rejectOld!:(error:unknown)=>void
    vi.mocked(periodApi.read).mockImplementationOnce(()=>new Promise((_resolve,reject)=>rejectOld=reject))
    await open('/?factory=huakang-c&view=period&month=2026-09&event_id=original-event')
    await button('月结总览').trigger('click')
    vi.mocked(ordersApi.list).mockRejectedValueOnce({response:{status}})
    await overviewForm().trigger('submit');await flushPromises()
    rejectOld(new Error('late error'));await flushPromises()
    await button('重新读取月结工作区').trigger('click');await flushPromises()
    await button('内部月结').trigger('click');await flushPromises()
    if(status===403){expect(button('重试原月结记录')).toBeUndefined();expect(wrapper.text()).not.toContain('original-event')}
    else{
      expect(button('重试原月结记录')).toBeDefined()
      vi.mocked(periodApi.read).mockResolvedValue({month:'2026-09',revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]})
      await button('重试原月结记录').trigger('click');await flushPromises()
      expect(periodApi.read).toHaveBeenLastCalledWith('2026-09','original-event')
    }
  })
  it.each(['period','settlement','payment'] as const)('retries the exact failed historical %s target and separates a manual current read',async kind=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true,settlements_schema_ready:true,payments_schema_ready:true,permissions:['read','cost_read','settlement_read','payment_read']})
    const api=kind==='period'?periodApi:kind==='settlement'?settlementApi:paymentApi
    if(kind==='period')vi.mocked(periodApi.read).mockResolvedValue({month:'2026-09',revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]})
    if(kind==='settlement')vi.mocked(settlementApi.read).mockResolvedValue({revision:0,document_id:null,state:'open',selected_state:'open',event_id:null,statements:[],data:null,history:[],price_history:[]})
    if(kind==='payment')vi.mocked(paymentApi.read).mockResolvedValue({month:'2026-09',revision:0,rows:[],totals:[],documents:[],document_id:null,state:'open',selected_state:'open',event_id:null,data:null,history:[],replacements:[]})
    vi.mocked(api.read).mockRejectedValueOnce(new Error('offline')).mockRejectedValueOnce(new Error('still offline'))
    await open(`/?factory=huakang-c&view=${kind}&month=2026-09&document_id=original-doc&event_id=original-event`)
    const retry=kind==='period'?'重试原月结记录':kind==='settlement'?'重试原结算记录':'重试原付款记录'
    const expected=kind==='period'?['2026-09','original-event']:['2026-09','original-doc','original-event']
    await button(retry).trigger('click');await flushPromises()
    expect(api.read).toHaveBeenLastCalledWith(...expected)
    expect(button(retry)).toBeDefined()
    await button(retry).trigger('click');await flushPromises()
    expect(api.read).toHaveBeenLastCalledWith(...expected)
    expect(button(retry)).toBeUndefined()
    const generic=kind==='period'?'读取当前最新版':kind==='settlement'?'读取外发结算':'读取付款登记'
    await button(generic).trigger('click');await flushPromises()
    expect(vi.mocked(api.read).mock.calls.at(-1)).toEqual(kind==='period'?['2026-09',undefined]:['2026-09',undefined,undefined])
  })
  it.each(['period','settlement','payment'] as const)('clears the failed %s read target after an explicit authorization denial',async kind=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true,settlements_schema_ready:true,payments_schema_ready:true,permissions:['read','cost_read','settlement_read','payment_read']})
    const api=kind==='period'?periodApi:kind==='settlement'?settlementApi:paymentApi
    vi.mocked(api.read).mockRejectedValueOnce(new Error('offline')).mockRejectedValueOnce({response:{status:403}})
    await open(`/?factory=huakang-c&view=${kind}&month=2026-09&document_id=private-doc&event_id=private-event`)
    const retry=kind==='period'?'重试原月结记录':kind==='settlement'?'重试原结算记录':'重试原付款记录'
    await button(retry).trigger('click');await flushPromises()
    expect(button(retry)).toBeUndefined()
  })
  it('does not replay a pending historical link after the user explicitly chooses another view',async()=>{
    let resolve!:(value:Access)=>void
    vi.mocked(cuttingApi.access).mockReturnValueOnce(new Promise(r=>resolve=r))
    await open('/?factory=huakang-c&view=period&month=2026-08')
    await button('冻结报表').trigger('click')
    resolve({...rights,periods_schema_ready:true});await flushPromises()
    expect(periodApi.read).not.toHaveBeenCalled()
    expect(button('冻结报表').attributes('aria-pressed')).toBe('true')
  })
  it('recovers a historical month and frozen event after a failed initial access read',async()=>{
    vi.mocked(cuttingApi.access).mockRejectedValueOnce(new Error('offline')).mockResolvedValue({...rights,periods_schema_ready:true})
    vi.mocked(periodApi.read).mockImplementation(async month=>({month,revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]}))
    await open('/?factory=huakang-c&view=period&month=2026-08&event_id=frozen-august')
    expect(periodApi.read).not.toHaveBeenCalled()
    await button('重新读取月结工作区').trigger('click');await flushPromises()
    expect(periodApi.read).toHaveBeenCalledWith('2026-08','frozen-august')
    expect(wrapper.findComponent({name:'CuttingMonthlyOverview'}).props('month')).toBe('2026-08')
  })
  it('retries failed order-list loading before restoring the exact historical payment document',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,payments_schema_ready:true,permissions:['read','payment_read']})
    vi.mocked(ordersApi.list).mockRejectedValueOnce(new Error('offline')).mockResolvedValue({data:[order],total:1,page:1,page_size:50})
    vi.mocked(paymentApi.read).mockResolvedValue({month:'2026-08',current_month:'2026-09',revision:1,rows:[],totals:[],documents:[],document_id:'payment-8',state:'open',selected_state:'open',event_id:null,data:null,history:[],replacements:[]})
    await open('/?factory=huakang-c&view=payment&month=2026-08&document_id=payment-8&event_id=old-payment-event')
    expect(paymentApi.read).not.toHaveBeenCalled()
    await button('重新读取月结工作区').trigger('click');await flushPromises()
    expect(paymentApi.read).toHaveBeenCalledWith('2026-08','payment-8','old-payment-event')
  })
  it('synchronizes a financial deep link without an order to overview, exports and tab reentry',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true})
    vi.mocked(periodApi.read).mockImplementation(async month=>({month,revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]}))
    await open('/?factory=huakang-c&view=period&month=2026-08')
    expect((wrapper.get('[aria-label="核对月份"]').element as HTMLInputElement).value).toBe('2026-08')
    await button('月结总览').trigger('click');await flushPromises()
    await button('冻结报表').trigger('click');await flushPromises()
    expect(wrapper.findComponent({name:'CuttingMonthlyOverview'}).props('month')).toBe('2026-08')
    await button('内部月结').trigger('click');await flushPromises()
    expect((wrapper.findComponent({name:'CuttingPeriodClosing'}).get('input[type=month]').element as HTMLInputElement).value).toBe('2026-08')
  })

  it('does not change overview month or discard a reason when an in-page historical switch is cancelled',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true})
    vi.mocked(periodApi.read).mockImplementation(async month=>({month,revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]}))
    await open('/?factory=huakang-c&view=period&month=2026-08')
    await wrapper.get('input[maxlength="500"]').setValue('八月尚未保存的依据')
    await button('月结总览').trigger('click');await flushPromises()
    vi.spyOn(window,'confirm').mockReturnValue(false)
    wrapper.findComponent({name:'CuttingMonthlyOverview'}).vm.$emit('open','period','2026-09','')
    await flushPromises()
    expect((wrapper.get('[aria-label="核对月份"]').element as HTMLInputElement).value).toBe('2026-08')
    expect((wrapper.get('input[maxlength="500"]').element as HTMLInputElement).value).toBe('八月尚未保存的依据')
    expect(periodApi.read).not.toHaveBeenCalledWith('2026-09',undefined)
  })

  it('asks once for a committed same-route cross-month link and keeps cancelled navigation intact',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,periods_schema_ready:true})
    vi.mocked(periodApi.read).mockImplementation(async month=>({month,revision:0,state:'open',selected_state:'open',event_id:null,data:null,history:[],locked_months:[]}))
    const router=await open('/?factory=huakang-c&view=period&month=2026-08')
    await wrapper.get('input[maxlength="500"]').setValue('八月复核依据')
    const confirm=vi.spyOn(window,'confirm').mockReturnValue(false)
    await router.push('/?factory=huakang-c&view=period&month=2026-09');await flushPromises()
    expect(router.currentRoute.value.query.month).toBe('2026-08')
    expect((wrapper.get('input[maxlength="500"]').element as HTMLInputElement).value).toBe('八月复核依据')
    confirm.mockReturnValue(true).mockClear()
    await router.push('/?factory=huakang-c&view=period&month=2026-09');await flushPromises()
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(periodApi.read).toHaveBeenLastCalledWith('2026-09',undefined)
    expect((wrapper.get('input[maxlength="500"]').element as HTMLInputElement).value).toBe('')
  })

  it('awaits parent authorization before opening a same-route payment trace',async()=>{
    const granted={...rights,payments_schema_ready:true,permissions:['read','payment_read']}
    vi.mocked(cuttingApi.access).mockResolvedValue(granted)
    const router=await open()
    let resolve!:(value:Access)=>void
    vi.mocked(cuttingApi.access).mockReturnValueOnce(new Promise(r=>resolve=r))
    const payment:PaymentRecord={month:'2026-09',current_month:'2026-09',revision:1,rows:[],totals:[],documents:[],document_id:'payment-9',state:'open',selected_state:'open',event_id:null,data:null,history:[],replacements:[]}
    vi.mocked(paymentApi.read).mockResolvedValue(payment)
    await router.push('/?factory=huakang-c&view=payment&month=2026-09&document_id=payment-9')
    await flushPromises()
    expect(paymentApi.read).not.toHaveBeenCalled()
    resolve(granted);await flushPromises()
    expect(paymentApi.read).toHaveBeenCalledWith('2026-09','payment-9',undefined)
  })
  it('pages complete scoped traces without changing the parent totals and reports conflicts',async()=>{
    const data={...snapshot,history_pagination:{page:1,page_size:20,total:45,scope:'all' as const,token:'evidence'}}
    vi.mocked(closingApi.read).mockResolvedValue(data)
    await open();await button('月度核对').trigger('click');await flushPromises()
    await button('来源及更正追溯').trigger('click')
    vi.mocked(closingApi.read).mockResolvedValueOnce({...data,history_pagination:{...data.history_pagination,page:2}})
    await button('下一页历史').trigger('click');await flushPromises()
    expect(closingApi.read).toHaveBeenLastCalledWith('line','2026-10',true,2,'all','evidence')
    expect(wrapper.text()).toContain('第 2 页 · 共 45')
    vi.mocked(closingApi.read).mockRejectedValueOnce({response:{status:409,data:{detail:'核对依据已变化，请刷新'}}})
    await button('下一页历史').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('核对依据已变化')
    expect(wrapper.text()).toContain('第 2 页 · 共 45')
  })
  it('returns directly to the linked order and month beyond the list page',async()=>{
    vi.mocked(ordersApi.read).mockResolvedValue(order)
    const router=await open('/?factory=huakang-c&line_id=line&month=2026-09')
    expect(ordersApi.read).toHaveBeenCalledWith('line');expect(ordersApi.list).not.toHaveBeenCalled()
    expect(closingApi.read).toHaveBeenCalledWith('line','2026-09',true)
    expect(router.currentRoute.value.query.line_id).toBe('line')
    await wrapper.get('input[aria-label="核对月份"]').setValue('2026-08');await flushPromises()
    expect(router.currentRoute.value.query).toMatchObject({line_id:'line',month:'2026-09'})
  })
  it('retains the live report tab across refresh and restores the selected order, month and tab from the URL',async()=>{
    vi.mocked(ordersApi.read).mockResolvedValue(order)
    const router=await open('/?factory=huakang-c&view=overview&month=2026-10')
    await overviewForm().get('input[name=order_q]').setValue('ORDER-1')
    await overviewForm().trigger('submit');await flushPromises()
    await button('月度核对').trigger('click');await flushPromises()
    expect(router.currentRoute.value.query).toEqual({factory:'huakang-c',view:'overview',month:'2026-10',line_id:'line'})
    expect(ordersApi.read).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('截至核对日计划')

    await button('来源及更正追溯').trigger('click')
    await flushPromises()
    expect(router.currentRoute.value.query.report_tab).toBe('trace')
    const updated={...snapshot,generated_at:'2026-10-15T13:00:00+08:00'}
    vi.mocked(closingApi.read).mockResolvedValueOnce(updated)
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    expect(button('来源及更正追溯').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('time').text()).toBe('2026-10-15 13:00:00（北京时间）')
    expect(wrapper.get('time').attributes('datetime')).toBe(updated.generated_at)
    expect(closingApi.read).toHaveBeenCalledTimes(2)

    await wrapper.get('input[aria-label="核对月份"]').setValue('2026-09');await flushPromises()
    expect(router.currentRoute.value.query.month).toBe('2026-10')
    vi.mocked(closingApi.read).mockResolvedValue({...snapshot,month:'2026-09'})
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    expect(button('来源及更正追溯').attributes('aria-pressed')).toBe('true')
    expect(router.currentRoute.value.query.month).toBe('2026-09')

    const path=router.currentRoute.value.fullPath
    wrapper.unmount()
    const restored=await open(path)
    expect(ordersApi.read).toHaveBeenCalledWith('line')
    expect(closingApi.read).toHaveBeenLastCalledWith('line','2026-09',true)
    expect(wrapper.text()).toContain('当前订单：ORDER-1')
    expect(button('来源及更正追溯').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get<HTMLInputElement>('input[aria-label="核对月份"]').element.value).toBe('2026-09')
    await overviewForm().trigger('submit');await flushPromises()
    expect(restored.currentRoute.value.query).toEqual({factory:'huakang-c',view:'overview',month:'2026-09'})
    expect(wrapper.text()).not.toContain('当前订单：')
  })
  it('retries an interrupted live preview by its original order, month and tab without reopening the order list',async()=>{
    const router=await open('/?factory=huakang-c&view=overview&month=2026-10')
    await button('月度核对').trigger('click');await flushPromises()
    await button('材料费用试算').trigger('click');await flushPromises()
    await wrapper.get('input[aria-label="核对月份"]').setValue('2026-09');await flushPromises()
    vi.mocked(cuttingApi.access).mockRejectedValueOnce(new Error('offline'))
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('ORDER-1 · 2026-09 · 材料费用试算')
    expect(router.currentRoute.value.query).toMatchObject({month:'2026-10',line_id:'line',report_tab:'costs'})
    expect(wrapper.text()).not.toContain('16.25')
    expect(button('重新读取月结工作区')).toBeUndefined()
    await button('月结总览').trigger('click');await flushPromises()
    expect(button('重试原订单预览')).toBeDefined()

    vi.mocked(closingApi.read).mockRejectedValueOnce({response:{status:503}})
    await button('重试原订单预览').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('ORDER-1 · 2026-09 · 材料费用试算')
    expect(closingApi.read).toHaveBeenLastCalledWith('line','2026-09',true)

    vi.mocked(closingApi.read).mockResolvedValueOnce({...snapshot,month:'2026-09'})
    await button('重试原订单预览').trigger('click');await flushPromises()
    expect(closingApi.read).toHaveBeenLastCalledWith('line','2026-09',true)
    expect(ordersApi.list).toHaveBeenCalledTimes(1)
    expect(ordersApi.read).not.toHaveBeenCalled()
    expect(button('材料费用试算').attributes('aria-pressed')).toBe('true')
    expect(router.currentRoute.value.query).toMatchObject({month:'2026-09',line_id:'line',report_tab:'costs'})
    expect(button('重试原订单预览')).toBeUndefined()
  })
  it.each([401,403])('clears the exact live retry target if access is denied during retry (%i)',async status=>{
    await open('/?factory=huakang-c&view=overview&month=2026-10')
    await button('月度核对').trigger('click');await flushPromises()
    vi.mocked(closingApi.read).mockRejectedValueOnce(new Error('offline'))
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    expect(button('重试原订单预览')).toBeDefined()
    expect(wrapper.text()).toContain('上次取数时间')
    vi.mocked(cuttingApi.access).mockRejectedValueOnce({response:{status,data:{detail:'权限已变更'}}})
    await button('重试原订单预览').trigger('click');await flushPromises()
    expect(closingApi.read).toHaveBeenCalledTimes(2)
    expect(button('重试原订单预览')).toBeUndefined()
    expect(wrapper.text()).not.toContain('ORDER-1')
    expect(wrapper.text()).not.toContain('上次取数时间')
    expect(wrapper.text()).toContain('权限已变更')
  })
  it('keeps the matching preview, focuses retry after failures and focuses the preview title after success',async()=>{
    const initial={...snapshot,generated_at:'2026-10-15T04:00:00.987654Z'}
    vi.mocked(closingApi.read).mockResolvedValueOnce(initial)
    await open('/?factory=huakang-c&view=overview&month=2026-10',document.body)
    await button('月度核对').trigger('click');await flushPromises()
    await button('材料费用试算').trigger('click')

    vi.mocked(cuttingApi.access).mockRejectedValueOnce(new Error('offline'))
    const refresh=button('刷新所选订单核对')
    refresh.element.focus();await refresh.trigger('click');await flushPromises()
    const retry=button('重试原订单预览')
    expect(document.activeElement).toBe(retry.element)
    expect(wrapper.get('[role=alert]').text()).toBe('刷新失败，仍显示上次结果，请检查网络后重试')
    expect(wrapper.text()).toContain('上次取数时间：2026-10-15 12:00:00（北京时间）')
    expect(wrapper.get('time').attributes('datetime')).toBe(initial.generated_at)
    expect(wrapper.text()).toContain('上次取数依据')
    expect(wrapper.text()).toContain('16.25')

    vi.mocked(closingApi.read).mockRejectedValueOnce({response:{status:503,data:{detail:'月结服务暂不可用'}}})
    await retry.trigger('click');await flushPromises()
    expect(document.activeElement).toBe(retry.element)
    expect(wrapper.get('[role=alert]').text()).toBe('刷新失败，仍显示上次结果。月结服务暂不可用')
    expect(wrapper.text()).toContain('上次取数时间：2026-10-15 12:00:00（北京时间）')

    const refreshed={...snapshot,generated_at:'2026-10-15T13:00:00+08:00'}
    vi.mocked(closingApi.read).mockResolvedValueOnce(refreshed)
    await retry.trigger('click');await flushPromises()
    expect(document.activeElement?.tagName).toBe('H2')
    expect(document.activeElement?.textContent).toBe('月度核对预览')
    expect(wrapper.text()).toContain('取数时间：2026-10-15 13:00:00（北京时间）')
    expect(wrapper.get('time').attributes('datetime')).toBe(refreshed.generated_at)
    expect(wrapper.text()).not.toContain('上次取数时间')
    expect(button('材料费用试算').attributes('aria-pressed')).toBe('true')
  })
  it('leaves focus where the user moved it while retrying the live preview',async()=>{
    await open('/?factory=huakang-c&view=overview&month=2026-10',document.body)
    await button('月度核对').trigger('click');await flushPromises()
    vi.mocked(cuttingApi.access).mockRejectedValueOnce(new Error('offline'))
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    let finish!:(value:ClosingPreview)=>void
    vi.mocked(closingApi.read).mockReturnValueOnce(new Promise(resolve=>finish=resolve))
    const retry=button('重试原订单预览')
    retry.element.focus();await retry.trigger('click');await flushPromises()
    const other=button('月结总览').element
    other.focus();finish(snapshot);await flushPromises()
    expect(document.activeElement).toBe(other)
    expect(wrapper.text()).not.toContain('刷新失败，仍显示上次结果')
  })
  it('never shows the old cost report once the current access check removes the cost grant',async()=>{
    await open('/?factory=huakang-c&view=overview&month=2026-10')
    await button('月度核对').trigger('click');await flushPromises()
    await button('材料费用试算').trigger('click')
    expect(wrapper.text()).toContain('16.25')
    vi.mocked(cuttingApi.access).mockResolvedValueOnce({...rights,permissions:['read']})
    vi.mocked(closingApi.read).mockRejectedValueOnce({response:{status:503}})
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    expect(closingApi.read).toHaveBeenLastCalledWith('line','2026-10',false)
    expect(button('重试原订单预览')).toBeDefined()
    expect(wrapper.text()).not.toContain('上次取数时间')
    expect(wrapper.text()).not.toContain('16.25')
  })
  it('does not retain a previous preview for another order',async()=>{
    const other={...order,line_id:'other',snapshot:{...order.snapshot,reference_no:'ORDER-2'}}
    vi.mocked(ordersApi.list).mockResolvedValueOnce({data:[order,other],total:2,page:1,page_size:50})
    await open('/?factory=huakang-c&view=overview&month=2026-10')
    await button('月度核对').trigger('click');await flushPromises()
    await button('材料费用试算').trigger('click')
    vi.mocked(cuttingApi.access).mockRejectedValueOnce(new Error('offline'))
    const otherRow=wrapper.findAll('tr').find(row=>row.text().includes('ORDER-2'))!
    await otherRow.get('button').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('ORDER-2 · 2026-10')
    expect(wrapper.text()).not.toContain('上次取数时间')
    expect(wrapper.text()).not.toContain('16.25')
  })
  it('shows stale-plan warning and links to the exact task',async()=>{
    vi.mocked(closingApi.read).mockResolvedValue({...snapshot,plan_stale:true,issues:[{code:'outsourced_unreturned',message:'尚未收回10套',workspace:'reporting',document_id:'',task_id:'task-1'}]})
    await open();await button('月度核对').trigger('click');await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('计划依据已变化')
    const link=wrapper.findAll('a').find(a=>a.text()==='前往处理工作区')!
    expect(link.attributes('href')).toContain('line_id=line');expect(link.attributes('href')).toContain('focus_kind=task');expect(link.attributes('href')).toContain('focus_id=task-1')
  })
  it('separates opening evidence and renders voids without empty usage amounts',async()=>{
    vi.mocked(closingApi.read).mockResolvedValue({...snapshot,usage_documents:[{
      document_id:'old-use',effective:false,scope:{opening:false,period:false,earlier_history:true,period_history:false},
      context:{task_name:'任务A',resource_name:'车间A',item_name:'蓝布',unit:'米',issue_id:'issue-A'},history:[
        {id:'post',action:'post',version:1,day:'2026-09-30',actor:'文员',date:'2026-09-30',reason:'实际耗用',entry:{consumed_quantity:'2',loss_quantity:'0.5',counted_remaining:'1.5'}},
        {id:'void',action:'void',version:2,day:'2026-11-01',actor:'文员',date:'2026-11-01',reason:'更正',entry:{},replaced_by_document_id:'replacement'},
      ]
    }]})
    await open();await button('月度核对').trigger('click');await flushPromises();await button('来源及更正追溯').trigger('click')
    await button('期初形成依据').trigger('click')
    expect(wrapper.text()).toContain('蓝布');expect(wrapper.text()).toContain('原实发 issue-A');expect(wrapper.text()).toContain('原单位 米')
    const events=wrapper.findAll('.closing-trace article')
    expect(events[1]!.text()).toContain('作废操作，不新增耗用或盘余');expect(events[1]!.text()).not.toContain('正常耗用')
    expect(wrapper.findAll('a').find(a=>a.text()==='replacement')!.attributes('href')).toContain('focus_id=replacement')
    await button('本期发生及更正').trigger('click');expect(wrapper.text()).not.toContain('old-use')
  })
  it('shows live period and price basis without presenting a closed period',async()=>{
    await open();await button('月度核对').trigger('click');await flushPromises()
    expect(wrapper.text()).toContain('2026-10-01 至 2026-10-15')
    expect(wrapper.text()).toContain('实时核对不代表锁月')
    expect(wrapper.text()).not.toContain('尚未冻结或锁月')
    await button('材料费用试算').trigger('click')
    expect(wrapper.text()).toContain('16.25');expect(wrapper.text()).toContain('当前已确认的原批次价格试算')
    expect(wrapper.text()).toContain('不是所选月末余额')
    expect(wrapper.findAll('button').some(b=>b.text()==='确认月结')).toBe(false)
  })
  it('clears the old month immediately and ignores a stale preview response',async()=>{
    await open();let resolve!:(v:ClosingPreview)=>void
    vi.mocked(closingApi.read).mockReturnValueOnce(new Promise(r=>resolve=r))
    await button('月度核对').trigger('click');await flushPromises()
    await wrapper.get('input[aria-label="核对月份"]').setValue('2026-09')
    resolve(snapshot);await flushPromises()
    expect(wrapper.text()).not.toContain('取数时间：')
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    expect(closingApi.read).toHaveBeenLastCalledWith('line','2026-09',true)
  })
  it('requests quantities only for a reader with no cost grant',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,permissions:['read']})
    const physical={...snapshot};delete physical.costs;delete physical.pending_pricing;delete physical.current_allocation_review
    vi.mocked(closingApi.read).mockResolvedValue(physical)
    await open();await button('月度核对').trigger('click');await flushPromises()
    expect(closingApi.read).toHaveBeenLastCalledWith('line',expect.any(String),false)
    await button('材料费用试算').trigger('click')
    expect(wrapper.text()).toContain('单独授予成本查询权限');expect(wrapper.text()).not.toContain('16.25')
  })
  it.each([401,403])('removes quantities and cost caches after %i',async status=>{
    await open();await button('月度核对').trigger('click');await flushPromises();await button('材料费用试算').trigger('click')
    expect(wrapper.text()).toContain('16.25')
    vi.mocked(closingApi.read).mockRejectedValueOnce({response:{status,data:{detail:'权限已变更'}}})
    await button('刷新所选订单核对').trigger('click');await flushPromises()
    expect(wrapper.text()).not.toContain('16.25');expect(wrapper.text()).not.toContain('ORDER-1')
    expect(wrapper.text()).toContain('权限已变更')
  })
  it('does not load orders before schema readiness',async()=>{
    vi.mocked(cuttingApi.access).mockResolvedValue({...rights,reporting_schema_ready:false})
    await open();expect(ordersApi.list).not.toHaveBeenCalled();expect(wrapper.text()).toContain('显式迁移')
  })
  it('discards responses after navigation away',async()=>{
    const router=await open();let resolve!:(v:ClosingPreview)=>void
    vi.mocked(closingApi.read).mockReturnValueOnce(new Promise(r=>resolve=r))
    await button('月度核对').trigger('click');await flushPromises();await router.push('/away');resolve(snapshot);await flushPromises()
    expect(wrapper.text()).toBe('其他工作区')
  })
})

it('opens the actual payment panel from a settlement blocker in another month',async()=>{
  vi.mocked(cuttingApi.access).mockResolvedValue({...rights,settlements_schema_ready:true,payments_schema_ready:true,permissions:['read','settlement_read','payment_read']})
  const fee:FeeRecord={revision:1,document_id:'fee-1',state:'confirmed',selected_state:'confirmed',event_id:'fee-event',statements:[],history:[{id:'fee-event',action:'confirm',version:1,actor:'甲',actor_id:'a',date:'2026-10-16',reason:'核对'}],price_history:[],payment_dependencies:[{document_id:'payment-9',month:'2026-09',state:'confirmed',amount:'5.00',currency:'CNY',voucher_no:'PAY-09'}],data:{input:{factory_id:'huakang-c',operation_id:'o',expected_version:0,reason:'依据',document_id:'fee-1',month:'2026-10',basis_token:'b',selections:[],vendor_evidence:'已核对'},snapshot:{month:'2026-10',cutoff:'2026-10-16',resource_id:'v',resource_name:'外厂甲',currency:'CNY',rows:[],sets:1,total:'5.00',tax_basis:'inclusive',vendor_evidence:'已核对'},prepared_by:'a',submitted_by:'a',replaces_id:null}}
  const payment:PaymentRecord={month:'2026-09',current_month:'2026-09',revision:1,rows:[],totals:[],documents:[],document_id:'payment-9',state:'open',selected_state:'open',event_id:null,data:null,history:[],replacements:[]}
  vi.mocked(settlementApi.read).mockResolvedValue(fee);vi.mocked(paymentApi.read).mockResolvedValue(payment)
  await open();await button('读取外发结算').trigger('click');await flushPromises()
  await button('定位占用付款').trigger('click');await flushPromises()
  expect(paymentApi.read).toHaveBeenCalledWith('2026-09','payment-9',undefined)
  expect(wrapper.findAll('label').find(label=>label.text()==='付款月份')!.get('input').element.value).toBe('2026-09')
  expect(wrapper.findComponent({name:'CuttingMonthlyOverview'}).props('month')).toBe('2026-09')
})
