import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { createMemoryHistory, createRouter, RouterView } from 'vue-router'
import { createPinia } from 'pinia'
import { useAuthStore } from '@/stores/auth'
import type { Component } from 'vue'
import { semiInventorySetupApi as api, type SemiCount, type SemiInventorySetup } from '@/api/semiInventorySetup'
import SemiOpeningInventory from '../SemiOpeningInventory.vue'
import SemiStocktake from '../SemiStocktake.vue'

const http = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('@/lib/http', () => ({ http, getApiErrorMessage: () => '操作未完成' }))

let wrapper: VueWrapper
const batch = { id: 'SF-fc495', item_code: '0007', item_name: '半成品演练件', unit: '件', process_state: '车缝完成',
  lot: '00004', quantity: '10', quality_status: 'HOLD', batch_bucket: 'NORMAL', warehouse_name: '半成品一仓',
  location_label: '半成品一仓／A01' } as SemiInventorySetup['batches'][number]
const count: SemiCount = { count_no: 'PD-20261126-01', revision: 1, status: 'DRAFT', business_date: '2026-11-26',
  created_at: '2026-11-26T08:00:00+08:00', actor_name: '仓管', reason: '', events: [],
  lines: [{ batch_id: batch.id, actual: '', reason: '', snapshot: batch }] }
const fixture = (operate: boolean, correct: boolean): SemiInventorySetup =>
  ({ permissions: { read: true, operate, correct }, openings: [], batches: [batch], counts: [count] })

async function open(component: Component) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component }] })
  await router.push('/')
  await router.isReady()
  const pinia=createPinia(),auth=useAuthStore(pinia)
  auth.currentUser={id:'test-warehouse'} as NonNullable<typeof auth.currentUser>
  auth.isAuthenticated=true
  if(component===SemiOpeningInventory){
    const existing=http.get.getMockImplementation()
    http.get.mockImplementation(async (path:string,...args:unknown[])=>{
      const result=await existing?.(path,...args)
      return path.endsWith('/unfinished')?{data:{rows:[],original_options:[],permissions:result?.data?.permissions||{read:true,correct:false}}}:result
    })
  }
  wrapper = mount(RouterView, { global: { plugins: [router,pinia] }, attachTo: document.body })
  await flushPromises()
  return new DOMWrapper(document.body)
}
function button(body: DOMWrapper<Element>, label: string) {
  return body.findAll('button').find(b => b.text() === label)!
}
afterEach(() => { wrapper?.unmount(); vi.resetAllMocks(); document.body.innerHTML = '' })

describe('semi opening and stocktake', () => {
  it('uses multipart for preview and confirmation and preserves the files and token', async () => {
    const file = new File(['worksheet'], '期初库存.xlsx')
    http.get.mockResolvedValue({ data: fixture(true, true) })
    http.postForm.mockResolvedValueOnce({ data: { filename: '期初库存.xlsx', error_count: 0, new_count: 1, skip_count: 0, token: 'review',
      rows: [{ row_number: 2, action: 'NEW', errors: [], data: { item_code: '0007', batch_bucket: 'NORMAL' } }] } })
      .mockResolvedValueOnce({ data: { new_count: 1, skip_count: 0 } })
    const body = await open(SemiOpeningInventory)
    const picker = body.get<HTMLInputElement>('input[type=file]')
    Object.defineProperty(picker.element, 'files', { value: [file] })
    await picker.trigger('change')
    await body.get('[aria-label="原始库存清单编号"]').setValue('QC-001')
    await body.get('form').trigger('submit')
    await flushPromises()
    expect(body.text()).toContain('0007')
    await button(body, '确认期初入账').trigger('click')
    await flushPromises()
    expect(http.postForm.mock.calls.map(([path]) => path)).toEqual([
      '/warehouse-operations/semi/inventory-setup/preview', '/warehouse-operations/semi/inventory-setup/import'])
    for (const [, payload] of http.postForm.mock.calls) {
      expect(payload).toBeInstanceOf(FormData)
      expect(payload.get('file')).toBe(file)
      expect(payload.get('source_no')).toBe('QC-001')
    }
    expect(http.postForm.mock.calls[1]![1].get('token')).toBe('review')
  })

  it('shows template and history to a warehouse clerk without an upload control', async () => {
    http.get.mockResolvedValue({ data: fixture(true, false) })
    const body = await open(SemiOpeningInventory)
    expect(body.text()).toContain('暂无期初导入记录')
    expect(button(body, '下载标准模板')).toBeDefined()
    expect(body.find('input[type=file]').exists()).toBe(false)
    expect(button(body, '确认期初入账')).toBeUndefined()
  })

  it('lets a keeper save explicit zero without exposing posting and keeps the business number visible', async () => {
    http.get.mockResolvedValue({ data: fixture(true, false) })
    http.post.mockResolvedValue({ data: { ...count, revision: 2, lines: [{ ...count.lines[0], actual: '0', reason: '无实物' }] } })
    const body = await open(SemiStocktake)
    await button(body, '查看盘点单').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.text()).toContain('PD-20261126-01')
    expect(dialog.text()).not.toMatch(/SF-|\+08:00|\bHOLD\b/)
    expect(button(dialog, '确认过账')).toBeUndefined()
    await dialog.get('[aria-label="第 1 行实盘数量"]').setValue('0')
    await dialog.get('[aria-label="第 1 行差异原因"]').setValue('无实物')
    await button(dialog, '保存实盘草稿').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith(expect.stringContaining('/counts/PD-20261126-01'), expect.objectContaining({
      action: 'SAVE', expected_revision: 1, lines: [{ batch_id: batch.id, actual: '0', reason: '无实物' }],
    }))
  })

  it('marks the specific changed batch and blocks posting until the ledger is refreshed', async () => {
    http.get.mockResolvedValue({ data: { ...fixture(true, true), counts: [{ ...count, changed_batch_ids: [batch.id] }] } })
    const body = await open(SemiStocktake)
    await button(body, '查看盘点单').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.get('tr[data-changed=true]').text()).toContain('账面已变化')
    expect(button(dialog, '确认过账').attributes('disabled')).toBeDefined()
    expect(button(dialog, '更新账面并重盘')).toBeDefined()
    expect(http.post).not.toHaveBeenCalled()
  })

  it('uses public count numbers in API paths and withholds all write controls from readers', async () => {
    http.get.mockResolvedValue({ data: fixture(false, false) })
    const body = await open(SemiStocktake)
    expect(button(body, '新建盘点单')).toBeUndefined()
    await button(body, '查看盘点单').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.find('input').exists()).toBe(false)
    expect(button(dialog, '更新账面并重盘')).toBeUndefined()
    expect(button(dialog, '保存实盘草稿')).toBeUndefined()
    expect(button(dialog, '确认过账')).toBeUndefined()
    expect(api.workspace).toBeDefined()
    expect(http.post).not.toHaveBeenCalled()
  })
})
