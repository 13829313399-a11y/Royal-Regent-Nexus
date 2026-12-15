import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createPinia } from 'pinia'
import type { WarehouseOperationsWorkspace, WarehouseBatch, WarehouseDocument } from '@/api/warehouseOperations'
import Dialog from '../FabricRollIssueDialog.vue'

const api = vi.hoisted(() => ({ rollIssue: vi.fn() }))
vi.mock('@/api/warehouseOperations', () => ({ warehouseOperationsApi: api }))
let wrapper: VueWrapper
const body = new DOMWrapper(document.body)

async function open() {
  const material = { item_code: 'TY-BL-06', item_name: '珊瑚粉细纹布', unit: '码', process_state: '', material_category: 'FABRIC' }
  const batch = { ...material, id: 'A', lot: 'G', location_id: '1', location: 'A01', physical_roll: true,
    roll_no: 'TY-06A', received_on: '2026-12-12', available_quantity: '34', quantity: '34' } as WarehouseBatch
  const workspace: WarehouseOperationsWorkspace = {
    revision: 8, permissions: { read: true, operate: true, correct: false, quality: false },
    stock: [batch, { ...batch, id: 'B', roll_no: 'TY-06B', quantity: '3', available_quantity: '3', location: 'A02' }],
    documents: [{ id: 'R', kind: 'REQUEST', issued_quantity: '11', data: { ...material, quantity: '20', source_no: 'TY-LL-06', counterparty: '车缝六组' } } as WarehouseDocument],
  }
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: Dialog }] })
  await router.push('/')
  await router.isReady()
  wrapper = mount(Dialog, { attachTo: document.body, props: { workspace, requestId: 'R' }, global: { plugins: [router, createPinia()] } })
  await flushPromises()
}
const amount = (roll = 'A') => body.get<HTMLInputElement>(`input[aria-label="TY-06${roll} · A0${roll === 'A' ? 1 : 2} 实发数量（码）"]`)
const action = (name: string, roll = 'A') => body.get(`button[aria-label="${name} TY-06${roll} · A0${roll === 'A' ? 1 : 2}"]`)
const submit = () => body.get<HTMLButtonElement>('button[type="submit"]')

beforeEach(() => { vi.clearAllMocks(); api.rollIssue.mockResolvedValue({ documents: [] }) })
afterEach(() => { wrapper?.unmount(); document.body.innerHTML = '' })

describe('华康 C 逐卷发料', () => {
  it('先输入每卷实发量，按待发补齐差额，清空后按当前余量重算', async () => {
    await open()
    expect(amount().element.value).toBe('')
    expect(submit().element.disabled).toBe(true)
    await action('按待发', 'B').trigger('click')
    expect(amount('B').element.value).toBe('3')
    await amount('B').setValue('2.75')
    await action('按待发').trigger('click')
    expect(amount().element.value).toBe('6.25')
    await action('按待发').trigger('click')
    expect(amount().element.value).toBe('6.25')
    await amount('B').setValue('')
    await action('按待发').trigger('click')
    expect(amount().element.value).toBe('9')
    expect(body.text()).toContain('留架 25 码')
    expect(api.rollIssue).not.toHaveBeenCalled()
    await submit().trigger('click')
    await flushPromises()
    expect(api.rollIssue).toHaveBeenCalledWith(expect.objectContaining({
      items: [{ batch_id: 'A', original_id: 'R', quantity: '9', mode: 'CUT' }],
    }))
  })
  it('整卷和按待发可以互改，超发仍要求原因和主管审批', async () => {
    await open()
    await action('整卷').trigger('click')
    expect(amount().element.value).toBe('34')
    expect(body.text()).toContain('超发 25 码')
    expect(submit().text()).toBe('提交主管')
    expect(submit().element.disabled).toBe(true)
    await action('按待发').trigger('click')
    expect(amount().element.value).toBe('9')
    expect(submit().text()).toBe('确认发料')
    await amount().setValue('34.00')
    await body.get('textarea').setValue('整卷领用')
    await submit().trigger('click')
    await flushPromises()
    expect(api.rollIssue).toHaveBeenCalledWith(expect.objectContaining({
      approval_action: 'SUBMIT', reason: '整卷领用',
      items: [expect.objectContaining({ batch_id: 'A', mode: 'WHOLE' })],
    }))
  })
  it('扫码定位不擅自整卷发料，未填、超库存、超待发散剪和非法数量不能提交', async () => {
    await open()
    const scan = body.get('[aria-label="扫码或输入卷号"]')
    await scan.setValue('TY-06A')
    await scan.trigger('keydown.enter')
    await flushPromises()
    expect(document.activeElement).toBe(amount().element)
    expect(amount().element.value).toBe('')
    for (const invalid of ['0', '-1', '35', '0.0000001', '10', '']) {
      await amount().setValue(invalid)
      expect(submit().element.disabled).toBe(true)
      await body.get('form').trigger('submit')
    }
    expect(api.rollIssue).not.toHaveBeenCalled()
  })
})
