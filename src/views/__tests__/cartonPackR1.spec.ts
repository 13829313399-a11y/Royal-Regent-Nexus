import { describe,it,expect,vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { mountView,openNewRegularOrder,mockReceiptWorkspace,setupCartonWorkspace,findButton,pendingScheduleFixture,routeState,orderFixture,businessDateOffset,openOrderMoreActions,cartonApiMock } from './cartonProcurementHarness'
import { cartonMasterApi,emptyMaster,type MasterRecord } from '@/api/cartonMaster'
import * as summaryApi from '@/features/carton-procurement/scheduleSummary'
import { defineComponent } from 'vue'

const master={id:'PACK-R1-3',kind:'CONFIG',code:'00731',customer_code:'',status:'ACTIVE',revision:2,preferred:false,maintained:true,updated_at:'',sources:[],data:{product_name:'虚构品名',lines:[{packaging_type:'外箱',paper_quality:'A33',specification:'30*20*15',dimension_unit:'cm',unit:'个',usage_quantity:'3'}]}} as MasterRecord
describe('PACK-R1 single order view',()=>{
 setupCartonWorkspace()
 it('PACK-R1 clears hidden NEW and REUSE intent through edit/revert and no-master item switch while keeping typed data',async()=>{
   mockReceiptWorkspace([])
   vi.spyOn(cartonMasterApi,'get').mockResolvedValue({...emptyMaster(),records:[master],can_manage:true})
   const w=mountView('orders',{},true,'huadeng');await flushPromises()
   await openNewRegularOrder(w);await flushPromises()
   let form=w.get('[data-testid="order-form-overlay"] form')
   await form.get('[aria-label="货号"]').setValue('00731')
   await form.get('[aria-label="纸品类型 1"]').setValue('外箱')
   await form.get('[aria-label="每箱个数 1"]').setValue(3);await flushPromises()
   expect(form.get<HTMLInputElement>('[aria-label="纸质 1"]').element.value).toBe('A33')
   await form.get('[aria-label="纸质 1"]').setValue('B33')
   const newRadio=()=>form.findAll<HTMLInputElement>('input[name="pack-action"]').find(x=>x.element.parentElement?.textContent?.includes('另存为新包装'))!
   await newRadio().setValue(true)
   expect(newRadio().element.checked).toBe(true)
   await form.get('[aria-label="纸质 1"]').setValue('A33');await flushPromises()
   expect(form.text()).toContain('包装有效且无变化')
   expect(form.findAll('input[name="pack-action"]')).toHaveLength(0)
   await form.get('[aria-label="纸质 1"]').setValue('B33');await flushPromises()
   expect(newRadio().element.checked).toBe(false)
   await form.get('[aria-label="货号"]').setValue('00732');await flushPromises()
   expect(form.get<HTMLInputElement>('[aria-label="纸质 1"]').element.value).toBe('B33')
   await newRadio().setValue(true)
   await form.get('[aria-label="货号"]').setValue('00733');await flushPromises()
   expect(newRadio().element.checked).toBe(false)
   expect(form.get<HTMLInputElement>('[aria-label="纸质 1"]').element.value).toBe('B33')
   await newRadio().setValue(true)
   await form.get('[aria-label="每箱个数 1"]').setValue(6);await flushPromises()
   expect(newRadio().element.checked).toBe(false)
   expect(form.get<HTMLInputElement>('[aria-label="纸质 1"]').element.value).toBe('B33')
   await newRadio().setValue(true)
   routeState.query.factory='huakang-b';await flushPromises()
   if(!w.find('[data-testid="order-form-overlay"] form').exists()) await openNewRegularOrder(w)
   form=w.get('[data-testid="order-form-overlay"] form')
   expect(form.findAll<HTMLInputElement>('input[name="pack-action"]').some(x=>x.element.checked&&x.element.parentElement?.textContent?.includes('另存为新包装'))).toBe(false)
   w.unmount()
 })
 it('PACK-R1 editing existing REUSE draft does not submit stale hidden NEW',async()=>{
   const original=orderFixture('CT-PACK-R1',businessDateOffset(8),'CONFIRMED')
   const order={...original,factory_id:'huadeng',item_no:'00731',product_name:'虚构品名',master_config_id:master.id,master_config_revision:master.revision,master_config_action:'REUSE' as const,lines:[{...original.lines[0]!,...master.data.lines![0],usage_quantity:'3'}]}
   mockReceiptWorkspace([order]);cartonApiMock.updateOrder.mockResolvedValue({...order,revision:2})
   vi.spyOn(cartonMasterApi,'get').mockResolvedValue({...emptyMaster(),records:[master],can_manage:true})
   const w=mountView('orders',{},true,'huadeng');await flushPromises()
   await openOrderMoreActions(w.get(`[data-order-no="${order.order_no}"]`),order.order_no)
   await w.get(`[aria-label="修改 ${order.order_no} 订单"]`).trigger('click');await flushPromises()
   const form=w.get('[data-testid="order-form-overlay"] form')
   expect(form.text()).toContain('包装有效且无变化')
   await form.get('[aria-label="纸质 1"]').setValue('C33')
   const newRadio=form.findAll<HTMLInputElement>('input[name="pack-action"]').find(x=>x.element.parentElement?.textContent?.includes('另存为新包装'))!
   await newRadio.setValue(true)
   await form.get('[aria-label="纸质 1"]').setValue('A33');await flushPromises()
   expect(form.find('input[name="pack-action"]').exists()).toBe(false)
   await form.get('[aria-label="订单备注"]').setValue('虚构核对备注')
   await form.trigger('submit');await flushPromises()
   expect(cartonApiMock.updateOrder).toHaveBeenCalledTimes(1)
   expect(cartonApiMock.updateOrder.mock.calls[0]![1].master_config_action).not.toBe('NEW')
   w.unmount()
 })
 it('PACK-R1 single schedule keeps inner box when selected master only has outer',async()=>{
   mockReceiptWorkspace([])
   const source=pendingScheduleFixture('PACK-SCHEDULE',4,{item_no:'00731',carton_rule:'1/3',quantity:1501,product_name:'虚构品名'})
   vi.spyOn(cartonMasterApi,'get').mockResolvedValue({...emptyMaster(),records:[master],can_manage:true})
   vi.spyOn(summaryApi,'readScheduleSource').mockResolvedValue({row:source,filename:'虚构排期.xlsx'})
   const stub=defineComponent({emits:['order'],template:'<button @click="$emit(\'order\',{batch_id:\'BATCH-PACK\',source_sheet:\'ITEM表\',source_row:4,customer_code:\'DICKIE\',can_order:true})">PACK 排期下单</button>'})
   const w=mountView('weekly-check',{CartonScheduleSummary:stub,Teleport:true},true,'huadeng');await flushPromises()
   await findButton(w,'PACK 排期下单').trigger('click');await flushPromises()
   const form=w.get('[data-testid="order-form-overlay"] form')
   const papers=form.findAll<HTMLInputElement>('input[aria-label^="纸品类型 "]')
   expect(papers.map(x=>x.element.value).sort()).toEqual(['内箱','外箱'])
   const inner=papers.findIndex(x=>x.element.value==='内箱')+1
   expect(form.get<HTMLInputElement>(`[aria-label="每箱个数 ${inner}"]`).element.value).toBe('1')
   expect(form.get<HTMLInputElement>(`[aria-label="纸质 ${inner}"]`).element.value).toBe('')
   w.unmount()
 })
})
