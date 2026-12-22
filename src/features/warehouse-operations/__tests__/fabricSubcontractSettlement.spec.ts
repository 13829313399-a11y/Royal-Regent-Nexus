import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, expect, it, vi } from 'vitest'
import { subcontractApi, type Processor, type SettlementPreview, type StatementComparison } from '@/api/fabricSubcontract'
import Settlement from '../FabricSubcontractSettlement.vue'

const a: Processor = { id:'A', code:'A', name:'甲加工厂', processes:['捆条'], contact:'', phone:'', active:true }
const b: Processor = { ...a, id:'B', name:'乙加工厂' }
const preview = (through = '2026-12-10', plant = 'A'): SettlementPreview => ({
  start:'2026-11-29', through, revision:3, preview_hash:'hash', payable:plant === 'A' ? '21.00' : '49.00',
  confirmable:true, history:[], lines:plant === 'B' ? [] : [
    { id:'charge-1', order_id:'WW-123', fkb_no:'FKB-000123-FULL', receipt_id:'FB-RECEIPT', voucher:'DN-02',
      kind:'MINIMUM', business_date:'2026-12-02', quantity:'0', unit:'码', amount:'7.00',
      item_code:'ITEM-02', item_name:'蓝色布', article_no:'ART-02' },
    { id:'no-fkb', order_id:'WW-RAW', voucher:'DN-03', kind:'NORMAL',
      business_date:'2026-12-02', quantity:'20', unit:'码', amount:'14.00' },
  ],
})
const matches = (missing: string[]): StatementComparison => ({preview_hash:'hash', checks:[], missing})
function deferred<T>() {
  let resolve!: (value:T)=>void
  const promise = new Promise<T>(res => { resolve = res })
  return {promise, resolve}
}
const buttons = (wrapper: ReturnType<typeof mount>, text: string) =>
  wrapper.findAll('button').find(button => button.text() === text)!
async function open() {
  const router = createRouter({history:createMemoryHistory(),routes:[
    {path:'/modules/pmc-warehouse/fabric-warehouse/inventory',component:{template:'<div />'}},
  ]})
  await router.push('/modules/pmc-warehouse/fabric-warehouse/inventory')
  const wrapper = mount(Settlement, {props:{processor:a, revision:3, locked:false, canConfirm:true},global:{plugins:[router]}})
  await buttons(wrapper,'打开加工厂对账').trigger('click')
  await flushPromises()
  async function selectFile(name:string) {
    const input=wrapper.get('input[type=file]')
    const file=new File(['sample'],name)
    Object.defineProperty(input.element,'files',{value:[file],configurable:true})
    await input.trigger('change')
    return file
  }
  async function compare() { await wrapper.get('[aria-label="Excel 只读比对"] form').trigger('submit') }
  return {wrapper,selectFile,compare}
}
afterEach(() => vi.restoreAllMocks())

it('keeps reconciliation available without signing rights and clears stale confirmation fields', async () => {
  vi.spyOn(subcontractApi, 'statement').mockResolvedValue(preview())
  vi.spyOn(subcontractApi, 'compareStatement').mockResolvedValue(matches([]))
  const { wrapper, selectFile, compare } = await open()
  const amount = 'input[inputmode="decimal"]'
  await wrapper.get(amount).setValue('21.00')
  await wrapper.get('input[maxlength="255"]').setValue('已对账')
  await wrapper.setProps({ canConfirm: false })
  expect(wrapper.text()).toContain('仓库主管或经理')
  expect(wrapper.text()).not.toContain('确认应付（不付款）')
  expect(wrapper.find(amount).exists()).toBe(false)
  expect(buttons(wrapper, '下载本次明细').exists()).toBe(true)
  await selectFile('bill.xlsx')
  await compare()
  await flushPromises()
  expect(subcontractApi.compareStatement).toHaveBeenCalledOnce()
  expect(wrapper.emitted('save')).toBeUndefined()
  await wrapper.setProps({ canConfirm: true })
  expect((wrapper.get(amount).element as HTMLInputElement).value).toBe('')
  const button = buttons(wrapper, '确认应付（不付款）')
  expect(button.attributes('disabled')).toBeDefined()
  await wrapper.get(amount).setValue('21.00')
  await wrapper.get('input[maxlength="255"]').setValue('主管核对')
  await wrapper.get('form:has(input[inputmode="decimal"])').trigger('submit')
  expect(wrapper.emitted('save')?.[0]).toEqual(['/settlements', expect.objectContaining({
    processor_id: 'A', confirmed_amount: '21.00', evidence: '主管核对',
  })])
  wrapper.unmount()
})

it('shows FKB first and links a missing fee with its voucher, material and traceable order; falls back safely', async () => {
  vi.spyOn(subcontractApi,'statement').mockResolvedValue(preview())
  vi.spyOn(subcontractApi,'compareStatement').mockResolvedValue(matches(['charge-1','no-fkb','unresolved']))
  const {wrapper, selectFile, compare} = await open()
  expect(wrapper.get('.settlement-order a').text()).toBe('FKB-000123-FULL')
  expect(wrapper.get('.settlement-order small').text()).toBe('内部单 WW-123')
  expect(wrapper.text()).not.toContain('模拟账单')
  await selectFile('missing.xlsx')
  await compare()
  await flushPromises()
  const missing = wrapper.get('details.settlement-missing')
  expect(missing.text()).toContain('最低消费补差 · 7.00 元')
  for (const value of ['DN-02','ITEM-02','货号 ART-02','蓝色布','内部单 WW-123','内部费用编号 unresolved']) {
    expect(missing.text()).toContain(value)
  }
  expect(missing.get('a').text()).toBe('FKB-000123-FULL')
  expect(missing.get('a').attributes('href')).toContain('subcontract_id=WW-123&subcontract_record=FB-RECEIPT')
  expect(missing.findAll('a')[1]!.text()).toBe('WW-RAW')
  expect(wrapper.emitted('save')).toBeUndefined()
  wrapper.unmount()
})

it('reselecting a workbook clears old omissions and discards a late upload response even when hashes coincide', async () => {
  vi.spyOn(subcontractApi,'statement').mockResolvedValue(preview())
  const late=deferred<StatementComparison>()
  const mock=vi.spyOn(subcontractApi,'compareStatement').mockResolvedValueOnce(matches(['charge-1']))
    .mockReturnValueOnce(late.promise).mockResolvedValueOnce(matches([]))
  const {wrapper, selectFile, compare} = await open()
  await selectFile('first.xlsx'); await compare(); await flushPromises()
  expect(wrapper.find('.settlement-missing').exists()).toBe(true)
  await selectFile('slow.xlsx')
  expect(wrapper.find('.settlement-missing').exists()).toBe(false)
  await compare()
  const latest=await selectFile('latest.xlsx')
  await compare(); await flushPromises()
  late.resolve(matches(['charge-1'])); await flushPromises()
  expect(mock).toHaveBeenLastCalledWith('A','2026-12-10',latest)
  expect(wrapper.text()).toContain('系统未匹配 0 笔')
  expect(wrapper.find('.settlement-missing').exists()).toBe(false)
  wrapper.unmount()
})

it('date and processor changes isolate old detail, selected files, and late statement/compare replies', async () => {
  const oldDate=deferred<SettlementPreview>(), oldPlant=deferred<SettlementPreview>(), nextPlant=deferred<SettlementPreview>()
  const upload=deferred<StatementComparison>()
  const load=vi.spyOn(subcontractApi,'statement').mockResolvedValueOnce(preview())
    .mockReturnValueOnce(oldDate.promise).mockReturnValueOnce(oldPlant.promise).mockReturnValueOnce(nextPlant.promise)
  vi.spyOn(subcontractApi,'compareStatement').mockReturnValue(upload.promise)
  const {wrapper,selectFile,compare}=await open()
  await selectFile('slow.xlsx'); await compare()
  await wrapper.get<HTMLInputElement>('input[type=date]').setValue('2026-12-11')
  expect(wrapper.find('input[type=file]').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('FKB-000123-FULL')
  await wrapper.get('form[aria-label="核对截止日"]').trigger('submit')
  await wrapper.get<HTMLInputElement>('input[type=date]').setValue('2026-12-12')
  oldDate.resolve(preview('2026-12-11')); upload.resolve(matches(['charge-1']))
  await flushPromises()
  expect(wrapper.get<HTMLInputElement>('input[type=date]').element.value).toBe('2026-12-12')
  expect(wrapper.text()).not.toContain('FKB-000123-FULL')
  await wrapper.get('form[aria-label="核对截止日"]').trigger('submit')
  await wrapper.setProps({processor:b}); await nextTick()
  oldPlant.resolve(preview('2026-12-12')); await flushPromises()
  expect(wrapper.text()).not.toContain('FKB-000123-FULL')
  nextPlant.resolve(preview('2026-12-13','B')); await flushPromises()
  expect(wrapper.text()).toContain('49.00 元')
  expect(wrapper.get<HTMLInputElement>('input[type=date]').element.value).toBe('2026-12-13')
  expect(wrapper.get<HTMLInputElement>('input[type=file]').element.value).toBe('')
  expect(load.mock.calls).toEqual([['A',''],['A','2026-12-11'],['A','2026-12-12'],['B','']])
  expect(wrapper.emitted('save')).toBeUndefined()
  wrapper.unmount()
})
