import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia } from 'pinia'
import { directoryApi } from '@/api/directory'
import { reasonApi } from '@/api/fabricReasons'
import { warehouseOperationsApi, type WarehouseDocument } from '@/api/warehouseOperations'
import type { SubOrder, SubWorkspace } from '@/api/fabricSubcontract'
import { departmentLinks, requestNames, uniqueNames } from '../fabricCatalog'
import Form from '../FabricSubcontractActionForm.vue'
import Choices from '../FabricReasonChoices.vue'

afterEach(() => vi.restoreAllMocks())
const order = { id:'A', process:'捆条', business_date:'2026-12-01', batches:[], outputs:[], events:[
  {kind:'ISSUE', recipient:'车缝部', destination:'车缝三组'},
  {kind:'ISSUE', recipient:'裁床', destination:'裁床一组'},
  {kind:'ISSUE', recipient:'车缝部', destination:'旧组', voided:true},
] } as unknown as SubOrder
const requests = [
  { kind:'REQUEST', data:{ counterparty:' 样板房 ' } },
  { kind:'REQUEST', data:{ counterparty:'旧记录' }, reversed:true },
  { kind:'RECEIPT', data:{ counterparty:'供应商' } },
] as WarehouseDocument[]

describe('布料仓资料联动', () => {
  it('只展示有效申请和实际领用去向，不把供应商或冲销记录当成班组', () => {
    expect(requestNames(requests)).toEqual(['样板房'])
    expect(uniqueNames([' A ', 'A', '', undefined])).toEqual(['A'])
    expect(departmentLinks([order])).toEqual([{ department:'车缝部', destination:'车缝三组' },{ department:'裁床', destination:'裁床一组' }])
  })
  it('委外领用只引用本厂部门，手填保留，选择部门时提供对应的已用去向', async () => {
    vi.spyOn(directoryApi,'getCatalog').mockResolvedValue({ organizations:[
      { id:'c', factory_id:'huakang-c', departments:[{id:'sewing',name:'车缝部'}] },
      { id:'b', factory_id:'huakang-b', departments:[{id:'b',name:'其他厂'}] },
    ] } as Awaited<ReturnType<typeof directoryApi.getCatalog>>)
    vi.spyOn(warehouseOperationsApi,'workspace').mockResolvedValue({ documents:requests } as Awaited<ReturnType<typeof warehouseOperationsApi.workspace>>)
    const wrapper = mount(Form, { global:{plugins:[createPinia()]}, props:{ data:{orders:[order]} as SubWorkspace, stage:'ISSUE', order, locked:false } })
    await flushPromises()
    const values = (key:string) => wrapper.findAll('datalist[id$="'+key+'"] option').map(o => o.attributes('value'))
    expect(values('-departments')).toContain('车缝部')
    expect(values('-departments')).not.toContain('其他厂')
    await wrapper.get('input[list$="-departments"]').setValue('车缝部')
    expect(values('-teams')).toEqual(['车缝三组','样板房'])
    await wrapper.get('input[list$="-teams"]').setValue('临时班组')
    expect(wrapper.get<HTMLInputElement>('input[list$="-teams"]').element.value).toBe('临时班组')
    expect(wrapper.emitted('save')).toBeUndefined()
    wrapper.unmount()
  })
  it('选择原因时保留现场说明，不代用户提交', async () => {
    vi.spyOn(reasonApi, 'choices').mockResolvedValue({ roll: ['整卷发料'], single: ['整卷送货'] })
    const wrapper = mount(Choices, { props: { page: 'roll', modelValue: '已核对' }, global: { plugins: [createPinia()] } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('整卷送货')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('update:modelValue')).toEqual([['整卷发料，已核对']])
    expect(wrapper.emitted('save')).toBeUndefined()
    wrapper.unmount()
  })
})
