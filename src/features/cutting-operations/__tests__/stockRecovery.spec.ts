import { afterEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import Stock from '../CuttingStockSummary.vue'
import OrderStock from '../CuttingOrderStockList.vue'
import { workspaceApi } from '../workspaceApi'

vi.mock('../workspaceApi',()=>import('./workspaceFixtures'))
const material='a'.repeat(64), day='2026-10-20'
const model={key:material,code:'FAB-001',name:'蓝布',spec:'A',color:'蓝',unit:'米'}
const totals={internal_quantity:'6',outsourced_quantity:'2',total_quantity:'8'}
const stock={day,page:1,page_size:50,total:2,data:[{...model,...totals},{...model,...totals,key:'b'.repeat(64),code:'QA-UNIT-KG',name:'单位不一致校验样本'}]}
const orders={...totals,material:model,day,page:1,page_size:20,total:1,data:[{
  line_id:'one',order_no:'ORD-1',item_no:'A',customer:'客户',locations:[{execution:'internal' as const,name:'裁床'}],remaining_quantity:'8',received_quantity:'10',remaining_percent:'80',
}]}
let wrapper: VueWrapper
afterEach(()=>{wrapper?.unmount();vi.restoreAllMocks();vi.unstubAllEnvs()})

async function mountStock(kind:'stock'|'orders'){
  const router=createRouter({history:createMemoryHistory(),routes:[{path:'/modules/production/cutting/materials',component:{template:'<div />'}}]})
  await router.push({path:'/modules/production/cutting/materials',query:{factory:'huakang-c',...(kind==='orders'?{view:'orders',material,day}:{})}})
  wrapper=kind==='stock'?mount(Stock,{attachTo:document.body,global:{plugins:[router]}}):
    mount(OrderStock,{props:{active:true,material,day},attachTo:document.body,global:{plugins:[router]}})
  await flushPromises()
  return router
}

describe('inventory read recovery',()=>{
  it.each(['stock','orders'] as const)('keeps successful %s data and read time, retries the failed filters and restores focus',async kind=>{
    const client=kind==='stock'?vi.spyOn(workspaceApi,'stockInventory').mockResolvedValue(stock):vi.spyOn(workspaceApi,'orderStockBalances').mockResolvedValue(orders)
    const router=await mountStock(kind)
    const field=wrapper.get<HTMLInputElement>('form input')
    const time=wrapper.findAll('p').find(p=>p.text().includes('取数时间'))!.text()
    const row=kind==='stock'?'.cutting-stock-card':'.cutting-order-stock-record'
    client.mockRejectedValueOnce(new Error('offline'))
    await field.setValue('FAILED')
    field.element.focus()
    await wrapper.get('form').trigger('submit');await flushPromises()
    const retry=wrapper.get('button[aria-disabled]')
    expect(document.activeElement).toBe(retry.element)
    expect(wrapper.find(row).exists()).toBe(true)
    expect(wrapper.text()).toContain(time)
    expect(wrapper.text()).toContain('仍显示上次结果')
    expect(router.currentRoute.value.query.stock_q??router.currentRoute.value.query.order_q).toBeUndefined()
    await field.setValue('UNQUERIED')
    await retry.trigger('click');await flushPromises()
    expect(client).toHaveBeenLastCalledWith(expect.objectContaining({q:'FAILED',page:1}))
    expect(router.currentRoute.value.query[kind==='stock'?'stock_q':'order_q']).toBe('FAILED')
    expect(field.element.value).toBe('UNQUERIED')
    expect(document.activeElement?.textContent).toBe(kind==='stock'?'物料余料':'订单余料')
    expect(wrapper.find('button[aria-disabled]').exists()).toBe(false)
  })

  it('keeps a deliberate focus move during a retry and clears results at an authorization denial',async()=>{
    const client=vi.spyOn(workspaceApi,'stockInventory').mockResolvedValue(stock)
    await mountStock('stock')
    client.mockRejectedValueOnce(new Error('offline'))
    await wrapper.get('form').trigger('submit');await flushPromises()
    let finish!: (value:typeof stock)=>void
    client.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}))
    const retry=wrapper.get('button[aria-disabled]')
    ;(retry.element as HTMLButtonElement).focus()
    await retry.trigger('click')
    const input=wrapper.get('input').element as HTMLInputElement
    input.focus()
    finish(stock);await flushPromises()
    expect(document.activeElement).toBe(input)
    client.mockRejectedValueOnce({response:{status:403,data:{detail:'无读取权限'}}})
    await wrapper.get('form').trigger('submit');await flushPromises()
    expect(wrapper.find('.cutting-stock-card').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('取数时间')
    expect(wrapper.text()).toContain('无读取权限')
  })

  it('omits only the configured acceptance sample from the default view',async()=>{
    vi.stubEnv('VITE_CUTTING_ACCEPTANCE_RELEASE','acceptance')
    vi.stubEnv('VITE_CUTTING_ACCEPTANCE_STOCK_SAMPLE_CODE','QA-UNIT-KG')
    vi.spyOn(workspaceApi,'stockInventory').mockResolvedValue(stock)
    await mountStock('stock')
    expect(wrapper.findAll('.cutting-stock-card')).toHaveLength(1)
    await wrapper.get('input').setValue('QA-UNIT-KG')
    await wrapper.get('form').trigger('submit');await flushPromises()
    expect(wrapper.text()).toContain('单位不一致校验样本')
  })

  it('discards late order balances after switching from one material and back',async()=>{
    const second='b'.repeat(64)
    const client=vi.spyOn(workspaceApi,'orderStockBalances').mockResolvedValue(orders)
    await mountStock('orders')
    let finish!: (value:typeof orders)=>void
    client.mockImplementationOnce(()=>new Promise(resolve=>{finish=resolve}))
    await wrapper.setProps({material:second})
    expect(wrapper.find('.cutting-order-stock-record').exists()).toBe(false)
    await wrapper.setProps({material})
    await flushPromises()
    expect(client).toHaveBeenLastCalledWith(expect.objectContaining({material}))
    finish({...orders,material:{...model,key:second,name:'另一物料'}})
    await flushPromises()
    expect(wrapper.get('.cutting-order-stock-header').text()).toContain('蓝布')
    expect(wrapper.text()).not.toContain('另一物料')
  })

  it('keeps the successful positive-balance filter from the server and the selected URL',async()=>{
    const api=vi.spyOn(workspaceApi,'stockInventory').mockResolvedValue(stock)
    const router=await mountStock('stock')
    const filter=wrapper.findAll('button').find(button=>button.text()==='有余料')!
    await filter.trigger('click');await flushPromises()
    expect(api).toHaveBeenLastCalledWith({q:'',page:1,positive_only:true})
    expect(router.currentRoute.value.query.stock_positive).toBe('1')
    expect(filter.attributes('aria-pressed')).toBe('true')
    await filter.trigger('click');await flushPromises()
    expect(api).toHaveBeenLastCalledWith({q:'',page:1})
    expect(router.currentRoute.value.query.stock_positive).toBeUndefined()
  })
})
