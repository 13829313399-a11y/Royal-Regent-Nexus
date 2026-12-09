import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CustomerPOPrices from '../CustomerPOPrices.vue'
const api = vi.hoisted(() => ({ status:vi.fn(), upload:vi.fn(), download:vi.fn() }))
vi.mock('@/api/customerOrderPrices', () => ({ customerOrderPrices:api }))
const state = { revision:2,count:3,file_name:'当前价格.xlsx',updated_at:'2026-12-08',can_write:true }
const props = { factoryId:'huakang-a',customerCode:'zuru',customerName:'ZURU' }
const button = (w:ReturnType<typeof mount>, text:string) => w.findAll('button').find(b=>b.text().includes(text))!
async function choose(w:ReturnType<typeof mount>) {
  const file = new File(['fixture'],'价格.xlsx')
  Object.defineProperty(w.get('input').element,'files',{value:[file],configurable:true})
  await w.get('input').trigger('change')
  return file
}
describe('customer PO prices',()=> {
  beforeEach(()=>{vi.clearAllMocks();api.status.mockResolvedValue(state)})
  it('imports within the selected scope and expected revision, then invalidates old preview',async()=>{
    api.upload.mockResolvedValue({...state,revision:3})
    const w=mount(CustomerPOPrices,{props});await flushPromises()
    const file=await choose(w);await button(w,'导入单价表').trigger('click');await flushPromises()
    expect(api.upload).toHaveBeenCalledWith('huakang-a','zuru',2,file)
    expect(w.text()).toContain('版本 3');expect(w.emitted('changed')).toHaveLength(1)
    w.unmount()
  })
  it('read-only users can download but cannot import',async()=>{
    api.status.mockResolvedValue({...state,can_write:false})
    const w=mount(CustomerPOPrices,{props});await flushPromises()
    expect(w.find('input[type=file]').exists()).toBe(false)
    expect(button(w,'下载当前价格表').exists()).toBe(true)
    w.unmount()
  })
  it('ignores old scope responses',async()=>{
    let resolve!:(value:typeof state)=>void
    api.status.mockReturnValueOnce(new Promise(r=>{resolve=r}))
    const w=mount(CustomerPOPrices,{props})
    api.status.mockResolvedValue({...state,file_name:'华兴价格.xlsx'})
    await w.setProps({factoryId:'huaxing'});await flushPromises();resolve(state);await flushPromises()
    expect(w.text()).toContain('华兴价格.xlsx');expect(w.text()).not.toContain('当前价格.xlsx')
    w.unmount()
  })
  it('does not report success from an import completed after scope change',async()=>{
    let resolve!:(value:typeof state)=>void
    api.upload.mockReturnValueOnce(new Promise(r=>{resolve=r}))
    const w=mount(CustomerPOPrices,{props});await flushPromises();await choose(w)
    await button(w,'导入单价表').trigger('click');await w.setProps({factoryId:'huaxing'});await flushPromises()
    resolve(state);await flushPromises();expect(w.emitted('changed')).toBeUndefined();w.unmount()
  })
})
