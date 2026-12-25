import { describe, it, expect, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import CuttingDirectRequests from '../CuttingDirectRequests.vue'
import { pendingBatches, groupsOf, eligible, directApi, type Pick } from '../directRequests'
import type { CuttingOrder } from '../ordersApi'

const material = {id:'m', revision:1, code:'C01', name:'蓝布', unit:'码', category:'FABRIC', spec:'', color:'蓝'}
function line(id:string,quantity:string):Pick {
  return {line_id:id, version:2, order_no:'PO-'+id, product_no:id, bom_version:2, row:0, stage:'裁床',
    code:'C01',name:'蓝布',unit:'码',fabric:true,warehouse:material,chosen:material,
    theoretical:'2', applied:'0', remaining:quantity, quantity, basis:'', included:true}
}
describe('order BOM requests',()=>{
  it('merges exact warehouse versions and units without rounding or losing per-order rows',()=>{
    const a=line('A','0.100001'), b=line('B','0.2')
    const c={...line('C','1'),chosen:{...material,revision:2}}
    const d={...line('D','1'),chosen:{...material,unit:'米'}}
    expect(groupsOf([a,b,c,d]).map(g=>g.total)).toEqual(['0.300001','1','1'])
    b.quantity='0.201'
    expect(groupsOf([a,b])[0]?.error).toContain('超过')
    b.included=false
    expect(groupsOf([a,b])[0]?.total).toBe('0.100001')
    expect(groupsOf([{...a,chosen:null}])[0]?.error).toContain('对应')
  })
  it('restores an uncertain command only for the same identity, even after losing write access',async()=>{
    const row={line_id:'A',current:{version:2}} as CuttingOrder
    const proto=HTMLDialogElement.prototype
    const show=vi.fn(function(this:HTMLDialogElement){this.open=true})
    const original={showModal:proto.showModal,close:proto.close}
    Object.assign(proto,{showModal:show,close(this:HTMLDialogElement){this.open=false}})
    vi.spyOn(directApi,'preview').mockResolvedValue({revision:10,fingerprint:'x',lines:[line('A','1')]})
    const post=vi.spyOn(directApi,'submit').mockRejectedValueOnce(new Error('timeout')).mockRejectedValueOnce({response:{status:401}})
    const check=vi.spyOn(directApi,'recover').mockResolvedValue({state:'committed',result:{batch_id:'test',ids:['a'],groups:[]}})
    try{
      const form=mount(CuttingDirectRequests,{props:{owner:'A'}})
      form.vm.open([row]);await flushPromises()
      for(let i=0;i<2;i++){await form.get('footer button:last-child').trigger('click');await flushPromises()}
      form.unmount()
      const other=mount(CuttingDirectRequests,{props:{owner:'B'}})
      expect(show).toHaveBeenCalledTimes(1)
      other.unmount()
      const restored=mount(CuttingDirectRequests,{props:{owner:'A',readOnly:true}})
      await flushPromises()
      expect(show).toHaveBeenCalledTimes(2)
      expect(restored.text()).not.toContain('重试原申请')
      expect(restored.get('footer button').text()).toContain('核对结果')
      await restored.get('footer button').trigger('click');await flushPromises()
      expect(check).toHaveBeenCalledWith(post.mock.calls[0]![0])
      expect(pendingBatches.size).toBe(0)
      restored.unmount()
    }finally{Object.assign(proto,original);pendingBatches.clear();vi.restoreAllMocks()}
  })
  it('submits selected source amounts without a plan and retries the same command after a lost response',async()=>{
    const audit={actor_id:'test',created_at:'2026-12-23',reason:'测试'}
    const rows=['A','B'].map((line_id):CuttingOrder=>{
      const dispatch_id='d-'+line_id, snapshot={status:'active'}
      return {line_id,dispatch_id,source_version:1,received_at:audit.created_at,needs_receipt:false,snapshot,
        current:{...audit,version:2,data:{order:snapshot,dispatch_id,purchase_reconciliation_required:false,
          requisition:null,batches:[],bom:{...audit,id:'B',factory_id:'huakang-c',code:'B001',version:2,
            kind:'bom',status:'published',data:{name:'测试',item_no:line_id,style:'',color:'',
              source_reference:'test',parts:[],requirements:[]}}}}}
    })
    expect(rows.every(eligible)).toBe(true)
    expect(eligible({...rows[0]!,needs_receipt:true})).toBe(false)
    expect(eligible({...rows[0]!,snapshot:{status:'cancelled'}})).toBe(false)
    const preview=vi.spyOn(directApi,'preview').mockResolvedValue({revision:10,fingerprint:'x',lines:[line('A','1'),line('B','2')]})
    const post=vi.spyOn(directApi,'submit').mockRejectedValueOnce(new Error('timeout')).mockResolvedValue({batch_id:'test',ids:['a','b'],groups:[]})
    const wrapper=mount(CuttingDirectRequests)
    try{
      const modal=wrapper.get('dialog').element as HTMLDialogElement
      modal.showModal=()=>{modal.open=true}
      modal.close=()=>{modal.open=false}
      wrapper.vm.open(rows);await flushPromises()
      expect(preview).toHaveBeenCalledWith([{line_id:'A',version:2},{line_id:'B',version:2}])
      expect(wrapper.text()).toContain('3 码')
      expect(wrapper.find('input[name="direct_due"]').exists()).toBe(false)
      const amount=wrapper.get('[aria-label="A 第1行申请量"]')
      const group=wrapper.get('details').element as HTMLDetailsElement
      group.open=true
      await amount.setValue('')
      await amount.setValue('1')
      expect(group.open).toBe(true)
      await amount.setValue('0.7')
      expect(group.open).toBe(true)
      expect(wrapper.text()).toContain('2.7 码')
      const send=()=>wrapper.get('footer button:last-child').trigger('click')
      await send(); await flushPromises()
      expect(wrapper.vm.discard()).toBe(false)
      expect(post.mock.calls[0]?.[0].parts.map(p=>p.quantity)).toEqual(['0.7','2'])
      expect(post.mock.calls[0]?.[0]).not.toHaveProperty('task_id')
      expect(post.mock.calls[0]?.[0].due_date).toBeNull()
      await send();await flushPromises()
      expect(post.mock.calls[0]?.[0]).toEqual(post.mock.calls[1]?.[0])
      expect(wrapper.emitted('submitted')).toHaveLength(1)
    }finally{wrapper.unmount();vi.restoreAllMocks()}
  })
})
