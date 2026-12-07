import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Book from '../BuzzBeeScheduleBook.vue'

const api = vi.hoisted(() => ({ read: vi.fn(), save: vi.fn(), download: vi.fn(), importFile: vi.fn(), revision: vi.fn() }))
vi.mock('@/api/buzzbeeSchedule', async original => ({ ...await original<typeof import('@/api/buzzbeeSchedule')>(), buzzbeeSchedule: api }))
const names = {order:'接单表',review:'正单评审表',bullet:'ITEM表-子弹枪',water:'ITEM表-水枪',set:'ITEM表-套装',figure:'ITEM表-公仔'}
const columns = [{key:'product_no',label:'货号',letter:'A'},{key:'quantity',label:'数量',letter:'B'}]
const wrappers: ReturnType<typeof mount>[] = []
function open() { const w = mount(Book); wrappers.push(w); return w }
function page(sheet: string) {
  return { initialized:true, can_write:true, can_export:true, import_enabled:true, filename:'排期.xlsx', revision:1, total:1, page_size:50,
    sheets:Object.entries(names).map(([key,label])=>({key,label,columns})),
    rows:[{id:sheet+'1', sheet, linked:true, position:4, values:{product_no:'001',quantity:'12'}, display:{},versions:{quantity:3}}] }
}
beforeEach(()=>{vi.resetAllMocks(); api.read.mockImplementation(async(s:string)=>page(s)); api.save.mockResolvedValue({updated:3,preserved:0})})
afterEach(()=>{for(const w of wrappers.splice(0)) w.unmount()})
describe('BuzzBee 在线排期',()=>{
  it('jumps, selects, copies and pastes across the former page boundary', async () => {
    api.read.mockImplementation(async (key: string) => {
      const book = page(key)
      book.rows = Array.from({length: 933}, (_, i) => ({...book.rows[0]!, id:'r'+i, position:i+4}))
      return {...book, total:933}
    })
    const w = open(); await flushPromises()
    expect(w.findAll('tbody th').length).toBeLessThan(100)
    const box = w.get('input[aria-label="单元格地址"]')
    await box.setValue('B53'); await box.trigger('keydown.enter'); await flushPromises()
    const first = w.get('button[data-row="r49"][data-key="quantity"]')
    await first.trigger('keydown',{key:'ArrowDown',shiftKey:true}); await flushPromises()
    const copy = vi.fn()
    await w.get('.bb-scroll').trigger('copy',{clipboardData:{setData:copy}})
    expect(copy).toHaveBeenCalledWith('text/plain','12\n12')
    await first.trigger('paste',{clipboardData:{getData:()=> '13\n14'}})
    await w.get('.bb-actions button').trigger('click'); await flushPromises()
    expect(api.save.mock.calls.at(-1)![0].map((c:{row_id:string}) => c.row_id)).toEqual(['r49','r50'])
    await box.setValue('B936'); await box.trigger('keydown.enter'); await flushPromises()
    expect(w.find('button[data-row="r932"]').exists()).toBe(true)
    expect(w.find('[aria-label="下一页工作表"]').exists()).toBe(false)
  })
  it('opens all six real sheets and retains the independent Excel output action', async()=>{
    const w=open(); await flushPromises()
    for(const [key,label] of Object.entries(names)){
      await w.findAll('.bb-sheets button').find(b=>b.text()===label)!.trigger('click'); await flushPromises()
      expect(api.read).toHaveBeenLastCalledWith(key,1,'')
    }
    await w.findAll('.bb-tools button').find(b=>b.text()==='输出排期')!.trigger('click')
    expect(api.download).toHaveBeenCalledWith('排期.xlsx')
  })
  it('keeps both versions of a conflicting edit and retries against the explicitly accepted revision',async()=>{
    const w=open(); await flushPromises()
    await w.get('button[data-key="quantity"]').trigger('click')
    await w.get('td input').setValue('16')
    api.save.mockRejectedValueOnce({isAxiosError:true,response:{status:409,data:{detail:{code:'cell_conflict',message:'单元格已被更新',row_id:'order1',field:'quantity',current:'15',version:4}}}})
    await w.get('td input').trigger('keydown.enter'); await flushPromises()
    expect(w.get('.bb-conflict').text()).toContain('线上值：15')
    expect(w.get('.bb-conflict').text()).toContain('我的输入：16')
    await w.get('.bb-conflict button:last-child').trigger('click'); await flushPromises()
    expect(api.save).toHaveBeenLastCalledWith([{row_id:'order1',field:'quantity',sheet:'order',base_value:'15',base_version:4,value:'16'}])
  })
  it('previews the pasted rectangle and saves all cells in one atomic request',async()=>{
    const w=open(); await flushPromises()
    await w.get('button[data-key="product_no"]').trigger('paste',{clipboardData:{getData:()=> '002\t20'}})
    expect(w.findAll('td.editing').map(c=>c.text())).toEqual(['002','20'])
    await w.get('.bb-actions button').trigger('click'); await flushPromises()
    expect(api.save).toHaveBeenCalledTimes(1)
    expect(api.save.mock.calls[0]![0]).toHaveLength(2)
  })
  it('locates the conflicting physical cell within a multi-cell paste before choosing a value',async()=>{
    const w=open(); await flushPromises()
    await w.get('button[data-key="product_no"]').trigger('paste',{clipboardData:{getData:()=> '20\t20'}})
    api.save.mockRejectedValueOnce({isAxiosError:true,response:{status:409,data:{detail:{code:'cell_conflict',message:'需核对',row_id:'order1',field:'quantity',current:'15',version:4}}}})
    await w.get('.bb-actions button').trigger('click'); await flushPromises()
    expect(w.get('.bb-conflict strong').text()).toContain('接单表 · B4 · 数量')
    expect(w.get('td.bb-conflicted button').attributes('data-key')).toBe('quantity')
    await w.get('.bb-conflict button:first-of-type').trigger('click'); await flushPromises()
    expect(api.save.mock.calls.at(-1)![0]).toEqual([expect.objectContaining({field:'product_no',value:'20'})])
  })
  it('restores a pending edit on returning to the same authenticated browser session',async()=>{
    const w=open(); await flushPromises(); await w.get('button[data-key="quantity"]').trigger('click')
    await w.get('td input').setValue('19'); wrappers.pop()!.unmount()
    const back=open(); await flushPromises()
    expect((back.get('td input').element as HTMLInputElement).value).toBe('19')
    await back.get('.bb-actions button:last-child').trigger('click')
    expect(api.save).not.toHaveBeenCalled()
  })
})
