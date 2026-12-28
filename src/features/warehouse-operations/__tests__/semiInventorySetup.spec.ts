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
let mountedAuth: ReturnType<typeof useAuthStore>
const batch = {
  id: 'SF-fc495',
  item_code: '0007',
  item_name: '半成品演练件',
  unit: '件',
  process_state: '车缝完成',
  lot: '00004',
  quantity: '10',
  quality_status: 'HOLD',
  batch_bucket: 'NORMAL',
  warehouse_name: '半成品一仓',
  location_label: '半成品一仓／A01',
} as SemiInventorySetup['batches'][number]
const count: SemiCount = {
  count_no: 'PD-20261126-01',
  revision: 1,
  status: 'DRAFT',
  business_date: '2026-11-26',
  created_at: '2026-11-26T08:00:00+08:00',
  actor_name: '仓管',
  owner_id: 'test-warehouse',
  owner_name: '仓管',
  reason: '',
  events: [],
  lines: [{ batch_id: batch.id, actual: '', reason: '', snapshot: batch }],
}
const fixture = (operate: boolean, correct: boolean): SemiInventorySetup => ({
  permissions: { read: true, operate, correct },
  openings: [],
  batches: [batch],
  counts: [count],
})

async function open(component: Component) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component }] })
  await router.push('/')
  await router.isReady()
  const pinia = createPinia(),
    auth = useAuthStore(pinia)
  mountedAuth = auth
  auth.currentUser = { id: 'test-warehouse' } as NonNullable<typeof auth.currentUser>
  auth.isAuthenticated = true
  if (component === SemiOpeningInventory) {
    const existing = http.get.getMockImplementation()
    http.get.mockImplementation(async (path: string, ...args: unknown[]) => {
      const result = await existing?.(path, ...args)
      if (path.endsWith('/carry'))
        return {
          data: {
            rows: [],
            tasks: [],
            cutoff_state: result?.data?.cutoff_state,
            permissions: result?.data?.permissions || { read: true, operate: false, correct: false },
          },
        }
      if (path.endsWith('/master'))
        return { data: { records: result?.data?.catalog || [], locations: [], can_manage: true } }
      return path.endsWith('/unfinished')
        ? {
            data: {
              rows: [],
              original_options: [],
              ...result?.data?.clues,
              permissions: result?.data?.permissions || { read: true, correct: false },
            },
          }
        : result
    })
  }
  wrapper = mount(RouterView, { global: { plugins: [router, pinia] }, attachTo: document.body })
  await flushPromises()
  return new DOMWrapper(document.body)
}
function button(body: DOMWrapper<Element>, label: string) {
  return body.findAll('button').find((b) => b.text() === label)!
}
afterEach(() => {
  wrapper?.unmount()
  vi.resetAllMocks()
  document.body.innerHTML = ''
})

describe('semi opening and stocktake', () => {
  it('preserves unsaved real count during an equal identity refresh, clears on authorization or actor change', async () => {
    http.get.mockResolvedValue({ data: fixture(true, false) })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    await body.get('[aria-label="第 1 行实盘数量"]').setValue('9')
    await body.get('[aria-label="第 1 行差异原因"]').setValue('同岗复点')
    const calls = http.get.mock.calls.length
    mountedAuth.currentUser = { ...mountedAuth.currentUser! }
    await flushPromises()
    expect(body.get<HTMLInputElement>('[aria-label="第 1 行实盘数量"]').element.value).toBe('9')
    expect(body.get<HTMLInputElement>('[aria-label="第 1 行差异原因"]').element.value).toBe('同岗复点')
    expect(http.get.mock.calls.length).toBe(calls)
    mountedAuth.authorizationVersion++
    await flushPromises()
    expect(body.find('[role=dialog]').exists()).toBe(false)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    mountedAuth.currentUser = { ...mountedAuth.currentUser!, id: 'another' }
    await flushPromises()
    expect(body.find('[role=dialog]').exists()).toBe(false)
  })

  it('uses multipart for preview and confirmation and preserves the files and token', async () => {
    const file = new File(['worksheet'], '期初库存.xlsx')
    http.get.mockResolvedValue({ data: fixture(true, true) })
    http.postForm
      .mockResolvedValueOnce({
        data: {
          filename: '期初库存.xlsx',
          error_count: 0,
          new_count: 1,
          skip_count: 0,
          token: 'review',
          rows: [{ row_number: 2, action: 'NEW', errors: [], data: { item_code: '0007', batch_bucket: 'NORMAL' } }],
        },
      })
      .mockResolvedValueOnce({ data: { new_count: 1, skip_count: 0 } })
    const body = await open(SemiOpeningInventory)
    await button(body, 'Excel 导入实物').trigger('click')
    await flushPromises()
    expect(body.text()).toContain('选择 Excel 文件')
    expect(body.text()).toContain('尚未选择文件')
    const picker = body.get<HTMLInputElement>('input[type=file]')
    Object.defineProperty(picker.element, 'files', { value: [file] })
    await picker.trigger('change')
    expect(body.text()).toContain('已选：期初库存.xlsx')
    await body.get('[aria-label="原始库存清单编号"]').setValue('QC-001')
    await body.get('form').trigger('submit')
    await flushPromises()
    expect(body.text()).toContain('0007')
    await button(body, '确认期初入账').trigger('click')
    await flushPromises()
    expect(http.postForm.mock.calls.map(([path]) => path)).toEqual([
      '/warehouse-operations/semi/inventory-setup/preview',
      '/warehouse-operations/semi/inventory-setup/import',
    ])
    for (const [, payload] of http.postForm.mock.calls) {
      expect(payload).toBeInstanceOf(FormData)
      expect(payload.get('file')).toBe(file)
      expect(payload.get('source_no')).toBe('QC-001')
    }
    expect(http.postForm.mock.calls[1]![1].get('token')).toBe('review')
  })

  it('lets a warehouse clerk preview but never post the opening import', async () => {
    http.get.mockResolvedValue({ data: fixture(true, false) })
    const body = await open(SemiOpeningInventory)
    await button(body, 'Excel 导入实物').trigger('click')
    await flushPromises()
    expect(body.text()).toContain('暂无期初导入记录')
    expect(button(body, '下载标准模板')).toBeDefined()
    expect(body.find('input[type=file]').exists()).toBe(true)
    expect(button(body, '确认期初入账')).toBeUndefined()
  })

  it('separates missing paperwork and does not confirm a worksheet with no new batches', async () => {
    http.get.mockResolvedValue({ data: fixture(true, true) })
    http.postForm.mockResolvedValueOnce({
      data: {
        filename: '已有.xlsx',
        new_count: 0,
        skip_count: 1,
        error_count: 0,
        token: 'no-new',
        rows: [{ row_number: 2, data: { source_line: '001' }, action: 'SKIP', errors: [] }],
      },
    })
    const body = await open(SemiOpeningInventory)
    await button(body, '缺单待核').trigger('click')
    await flushPromises()
    expect(button(body, '登记待核线索')).toBeDefined()
    expect(button(body, '登记开账原单')).toBeUndefined()
    expect(body.findAll('button').filter((b) => b.text().includes('刷新'))).toHaveLength(1)
    await button(body, 'Excel 导入实物').trigger('click')
    await flushPromises()
    const picker = body.get<HTMLInputElement>('input[type=file]')
    Object.defineProperty(picker.element, 'files', { value: [new File(['x'], '已有.xlsx')] })
    await picker.trigger('change')
    await body.get('[aria-label="原始库存清单编号"]').setValue('QC-002')
    await body.get('form').trigger('submit')
    await flushPromises()
    expect(button(body, '确认期初入账').attributes('disabled')).toBeDefined()
    expect(body.text()).toContain('无需再次入账')
    expect(http.postForm).toHaveBeenCalledTimes(1)
  })

  it('shares the confirmed cutoff on both worksheet and manual opening forms', async () => {
    http.get.mockResolvedValue({
      data: { ...fixture(true, true), cutoff_state: { status: 'FIXED', cutoff: '2026-11-30', dates: ['2026-11-30'] } },
    })
    const body = await open(SemiOpeningInventory)
    expect(body.find('input[type=file]').exists()).toBe(false)
    expect(body.findAll('button').filter((b) => b.text().includes('刷新'))).toHaveLength(1)
    await button(body, 'Excel 导入实物').trigger('click')
    await flushPromises()
    const cutoff = body.get<HTMLInputElement>('[aria-label="库存截止日"]')
    expect(cutoff.element.value).toBe('2026-11-30')
    expect(cutoff.attributes('readonly')).toBeDefined()
    await button(body, '逐笔承接').trigger('click')
    await flushPromises()
    await button(body, '登记开账原单').trigger('click')
    await flushPromises()
    const dates = body.findAll<HTMLInputElement>('.carry-form input[type=date]')
    expect(dates[0]?.element.value).toBe('2026-11-30')
    expect(dates[0]?.attributes('readonly')).toBeDefined()
    expect(body.text()).toContain('逐笔与表格共用')
  })

  it('loads only the active opening tab, separates totals and keeps a hidden error blocking the whole file', async () => {
    http.get.mockResolvedValue({ data: fixture(true, true) })
    const rows = Array.from({ length: 43 }, (_, index) => ({
      row_number: index + 2,
      action: index < 42 ? 'NEW' : 'ERROR',
      data: {
        source_line: String(index + 1),
        item_name: index === 42 ? '错行' : '演练',
        unit: index === 41 ? '双' : '片',
        quantity: index === 41 ? '2.5' : '1.1',
        item_code: '0007',
        batch_bucket: 'NORMAL',
      },
      errors: index === 42 ? ['部位不一致'] : [],
    }))
    http.postForm.mockResolvedValueOnce({
      data: { filename: '核对.xlsx', error_count: 1, new_count: 42, skip_count: 0, token: 'preview', rows },
    })
    const body = await open(SemiOpeningInventory)
    expect(http.get.mock.calls.some(([path]) => path.endsWith('/inventory-setup'))).toBe(false)
    await button(body, 'Excel 导入实物').trigger('click')
    await flushPromises()
    expect(http.get).toHaveBeenCalledWith(
      expect.stringMatching(/inventory-setup$/),
      expect.objectContaining({ params: { factory_id: 'huakang-c', section: 'opening' } }),
    )
    const picker = body.get<HTMLInputElement>('input[type=file]')
    Object.defineProperty(picker.element, 'files', { value: [new File(['x'], '核对.xlsx')] })
    await picker.trigger('change')
    await body.get('[aria-label="原始库存清单编号"]').setValue('QC-48')
    await body.get('form').trigger('submit')
    await flushPromises()
    expect(body.text()).toContain('45.1 片、2.5 双')
    expect(body.get<HTMLSelectElement>('[aria-label="筛选期初核对结果"]').element.value).toBe('ERROR')
    expect(body.text()).toContain('第 44 行')
    expect(body.text()).toContain('部位不一致')
    await body.get('[aria-label="筛选期初核对结果"]').setValue('NEW')
    expect(button(body, '确认期初入账').attributes('disabled')).toBeDefined()
    await button(body, '刷新').trigger('click')
    await flushPromises()
    expect(body.text()).toContain('已选：核对.xlsx')
    expect(button(body, '确认期初入账')).toBeUndefined()
    expect(http.postForm).toHaveBeenCalledTimes(1)
  })

  it('keeps known item part and original unit fixed and clears carried identity before switching to paper entry', async () => {
    const catalog = [
      { kind: 'PRODUCT', id: 'pt', code: 'PT-01', name: '配套耳片', part: '左耳', unit_code: 'PCE', status: 'ACTIVE' },
      { kind: 'UNIT', code: 'PCE', name: '片', id: 'u1', status: 'ACTIVE' },
    ]
    http.get.mockResolvedValue({ data: { ...fixture(true, false), catalog } })
    const body = await open(SemiOpeningInventory)
    await button(body, '登记开账原单').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    const product = dialog.get<HTMLSelectElement>('[aria-label="产品编码"]')
    expect(product.text()).toContain('PT-01 · 配套耳片 · 左耳')
    await product.setValue('PT-01')
    const part = dialog.findAll<HTMLInputElement>('input').find((e) => e.element.value === '左耳')
    expect(part?.attributes('readonly')).toBeDefined()
    const unit = dialog.get<HTMLInputElement>('[aria-label="产品原单位"]')
    expect(unit.element.value).toBe('片')
    expect(unit.attributes('readonly')).toBeDefined()
    await product.setValue(product.element.options[2]!.value)
    expect(dialog.get<HTMLInputElement>('[aria-label="产品编码"]').element.value).toBe('')
    expect(dialog.get<HTMLSelectElement>('[aria-label="产品原单位"]').element.value).toBe('')
    expect(dialog.findAll<HTMLInputElement>('input').some((e) => e.element.value === '左耳')).toBe(false)
    expect(http.post).not.toHaveBeenCalled()
  })

  it('keeps the original clue fixed, protects locked clues and filters before voiding', async () => {
    const clue = {
      kind: 'PACK_WAIT',
      source_no: 'BZ-048',
      source_line: '001',
      source_date: '2026-11-03',
      cutoff: '2026-11-30',
      reason: '待核六片',
      quantity: '6',
      unit: '片',
      status: 'PENDING_VERIFY',
      evidence_id: 'held',
    }
    const clues = {
      locked_months: ['2026-10'],
      rows: [{ ...clue, cutoff: '2026-10-31', source_no: 'BZ-047', evidence_id: 'locked' }, clue],
    }
    http.get.mockResolvedValue({ data: { ...fixture(true, true), clues } })
    http.post.mockResolvedValue({ data: { status: 'VOID' } })
    const body = await open(SemiOpeningInventory)
    await button(body, '缺单待核').trigger('click')
    await flushPromises()
    expect(body.text()).toContain('已锁账')
    expect(body.findAll('button').filter((b) => b.text() === '作废线索')).toHaveLength(1)
    await body.get('[aria-label="查找线索"]').setValue('ＢＺ－０４８')
    expect(body.text()).not.toContain('BZ-047')
    await button(body, '作废线索').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.text()).toContain('BZ-048 / 001')
    expect(dialog.find('select').exists()).toBe(false)
    expect(button(dialog, '确认作废').attributes('disabled')).toBeDefined()
    await dialog.get('[aria-label="清册作废原因"]').setValue('核实已签收')
    await button(dialog, '确认作废').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith(
      expect.stringMatching(/unfinished\/void$/),
      expect.objectContaining({ evidence_id: 'held', reason: '核实已签收' }),
    )
  })

  it('lets a keeper save explicit zero without exposing posting and keeps the business number visible', async () => {
    http.get.mockResolvedValue({ data: fixture(true, false) })
    http.post.mockResolvedValue({
      data: { ...count, revision: 2, lines: [{ ...count.lines[0], actual: '0', reason: '无实物' }] },
    })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.text()).toContain('PD-20261126-01')
    expect(dialog.text()).not.toMatch(/SF-|\+08:00|\bHOLD\b/)
    expect(button(dialog, '确认过账')).toBeUndefined()
    await dialog.get('[aria-label="第 1 行实盘数量"]').setValue('0')
    await dialog.get('[aria-label="第 1 行差异原因"]').setValue('无实物')
    await button(dialog, '保存实盘草稿').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledWith(
      expect.stringContaining('/counts/PD-20261126-01'),
      expect.objectContaining({
        action: 'SAVE',
        expected_revision: 1,
        lines: [{ batch_id: batch.id, actual: '0', reason: '无实物' }],
      }),
    )
  })

  it('orders optional later review before final confirmation and explains why changed review or actual requires reconfirmation', async () => {
    http.get.mockResolvedValue({ data: fixture(true, true) })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    await dialog.get('[aria-label="第 1 行实盘数量"]').setValue('9')
    await dialog.get('[aria-label="第 1 行差异原因"]').setValue('虚构差异')
    const checks = dialog.findAll<HTMLInputElement>('.semi-count-post-review input[type=checkbox]')
    expect(checks).toHaveLength(2)
    expect(checks[0]!.element.parentElement?.textContent).toContain('过账后待复核')
    expect(checks[1]!.element.parentElement?.textContent).toContain('已核对实盘数量')
    expect(dialog.text()).toContain('请最后勾选已核对')
    await checks[1]!.setValue(true)
    await checks[0]!.setValue(true)
    expect(checks[1]!.element.checked).toBe(false)
    expect(button(dialog, '确认过账').attributes('disabled')).toBeDefined()
    expect(dialog.text()).toContain('待复核安排有变，请重新勾选已核对')
    await checks[1]!.setValue(true)
    expect(button(dialog, '确认过账').attributes('disabled')).toBeUndefined()
    expect(dialog.text()).not.toContain('待复核安排有变')
    await dialog.get('[aria-label="第 1 行实盘数量"]').setValue('8')
    expect(checks[1]!.element.checked).toBe(false)
    expect(dialog.text()).toContain('实盘数量、日期或差异原因有变，请重新勾选已核对')
    expect(http.post).not.toHaveBeenCalled()
    await checks[1]!.setValue(true)
    http.post.mockResolvedValue({ data: { ...count, status: 'POSTED', revision: 2, review_pending: true } })
    await button(dialog, '确认过账').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledTimes(1)
    expect(http.post).toHaveBeenCalledWith(
      expect.stringContaining('/counts/PD-20261126-01'),
      expect.objectContaining({ action: 'POST', confirmed: true, review_pending: true }),
    )
  })

  it('submits a complete count once without an extra checkbox or warehouse posting, distinguishes zero from blank', async () => {
    http.get.mockResolvedValue({ data: fixture(true, false) })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.findAll('.semi-count-post-review input[type=checkbox]')).toHaveLength(0)
    expect(dialog.text()).not.toContain('差因尚未处理完')
    expect(dialog.text()).toContain('尚未盘点')
    expect(button(dialog, '提交主管确认').attributes('disabled')).toBeDefined()
    expect(button(dialog, '确认过账')).toBeUndefined()
    const actual = dialog.get('[aria-label="第 1 行实盘数量"]')
    await actual.setValue('0')
    expect(button(dialog, '提交主管确认').attributes('disabled')).toBeDefined()
    expect(dialog.text()).toContain('请填写差异原因')
    await actual.setValue('10')
    expect(button(dialog, '提交主管确认').attributes('disabled')).toBeUndefined()
    http.post.mockResolvedValue({ data: { ...count, status: 'PENDING', revision: 2 } })
    await button(dialog, '提交主管确认').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledTimes(1)
    expect(http.post).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({ action: 'SUBMIT', confirmed: true }),
    )
  })

  it('posts a balanced submission once from a supervisor with no duplicate attestation or change to stock', async () => {
    const pending = {
      ...count,
      owner_id: 'keeper',
      owner_name: '仓管甲',
      status: 'PENDING',
      lines: [{ ...count.lines[0]!, actual: '10.000000' }],
    }
    const data = { ...fixture(false, true), counts: [pending] }
    http.get.mockResolvedValue({ data })
    const body = await open(SemiStocktake)
    await button(body, '核对盘点').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.text()).toContain('账实相符')
    expect(dialog.find('input').exists()).toBe(false)
    expect(button(dialog, '其他办理')).toBeUndefined()
    expect(button(dialog, '退回负责人')).toBeDefined()
    const result = { ...pending, revision: 2, status: 'POSTED' }
    http.post.mockResolvedValue({ data: result })
    http.get.mockResolvedValue({ data: { ...data, counts: [result] } })
    await button(dialog, '确认过账').trigger('click')
    await flushPromises()
    expect(http.post).toHaveBeenCalledTimes(1)
    expect(http.post).toHaveBeenCalledWith(
      expect.any(String),
      expect.objectContaining({ action: 'POST', confirmed: true, review_pending: false, expected_revision: 1 }),
    )
    expect(dialog.text()).toContain('账实相符，库存不变')
    expect(button(dialog, '确认过账')).toBeUndefined()
  })

  it('keeps opposite differences separate, Enter stops at the required reason and clearing the differences resets follow-up', async () => {
    const pair = {
      ...count,
      lines: [count.lines[0], { ...count.lines[0], batch_id: 'second', snapshot: { ...batch, id: 'second' } }],
    }
    http.get.mockResolvedValue({ data: { ...fixture(true, true), counts: [pair] } })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    const first = dialog.get('[aria-label="第 1 行实盘数量"]'),
      second = dialog.get('[aria-label="第 2 行实盘数量"]')
    expect(dialog.find('[aria-label="第 1 行差异原因"]').exists()).toBe(false)
    await first.setValue('10')
    expect(dialog.find('[aria-label="第 1 行差异原因"]').exists()).toBe(false)
    await first.setValue('11')
    const why = dialog.get('[aria-label="第 1 行差异原因"]')
    await first.trigger('keydown', { key: 'Enter' })
    expect(document.activeElement).toBe(why.element)
    await why.setValue('重查到货一件')
    await why.trigger('keydown', { key: 'Enter' })
    expect(document.activeElement).toBe(second.element)
    await second.setValue('9')
    await dialog.get('[aria-label="第 2 行差异原因"]').setValue('实盘少一件')
    const checks = () => dialog.findAll<HTMLInputElement>('.semi-count-post-review input[type=checkbox]')
    expect(checks()).toHaveLength(2)
    expect(button(dialog, '确认过账').attributes('disabled')).toBeDefined()
    await checks()[0]!.setValue(true)
    await checks()[1]!.setValue(true)
    await first.setValue('10')
    expect(checks()[1]!.element.checked).toBe(false)
    await second.setValue('10')
    expect(checks()).toHaveLength(0)
    expect(button(dialog, '确认过账').attributes('disabled')).toBeUndefined()
    await second.setValue('8')
    expect(checks()[0]!.element.checked).toBe(false)
    expect(checks()[1]!.element.checked).toBe(false)
    expect(http.post).not.toHaveBeenCalled()
  })

  it('searches all count lines with normalized terms and offers only view for an undated future continuation', async () => {
    const deferred = {
      ...count,
      count_no: 'PD-20990101-01',
      owner_name: '仓管乙',
      business_date: '2099-01-01',
      lines: [
        count.lines[0],
        {
          ...count.lines[0],
          batch_id: 'extra',
          snapshot: { ...batch, id: 'extra', location_label: '半成品二仓／A14', lot: 'HK-04' },
        },
      ],
    }
    http.get.mockResolvedValue({ data: { ...fixture(true, true), counts: [count, deferred] } })
    const body = await open(SemiStocktake)
    const find = body.get('[aria-label="查找盘点单"]')
    await find.setValue('仓管乙 ｈｋ－０４ Ａ１４')
    expect(body.findAll('[data-count-number]')).toHaveLength(1)
    expect(body.text()).toContain('已延期')
    expect(button(body, '续办盘点')).toBeUndefined()
    expect(button(body, '查看盘点单')).toBeDefined()
    await button(body, '清空筛选').trigger('click')
    expect(body.findAll('[data-count-number]')).toHaveLength(2)
    expect(button(body, '续办盘点')).toBeDefined()
    await find.setValue('仓管乙')
    mountedAuth.authorizationVersion++
    await flushPromises()
    expect(body.get<HTMLInputElement>('[aria-label="查找盘点单"]').element.value).toBe('')
  })

  it('asks to remove only reversed count lines and carries the rest into the original draft', async () => {
    const kept = { ...count.lines[0]!, batch_id: 'second', actual: '9', reason: '盘少一件', snapshot: { ...batch, id: 'second' } }
    const doc = { ...count, lines: [count.lines[0]!, kept], changed_batch_ids:[batch.id], reversed_batch_ids:[batch.id] }
    http.get.mockResolvedValue({data:{...fixture(true, false),counts:[doc]}})
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    await button(dialog,'核对已冲销批次').trigger('click')
    expect(http.post).not.toHaveBeenCalled()
    expect(dialog.text()).toContain('原收已冲销')
    const next = {...count,revision:2,lines:[kept]}
    http.get.mockResolvedValue({data:{...fixture(true, false),counts:[next]}})
    http.post.mockResolvedValue({data:next})
    await button(dialog,'确认移出已冲销批次并更新账面').trigger('click')
    await flushPromises()
    expect(http.post.mock.calls.at(-1)?.[1]).toMatchObject({action:'REFRESH',remove_reversed_ids:[batch.id],lines:[{batch_id:batch.id},{batch_id:'second',actual:'9',reason:'盘少一件'}]})
    expect(dialog.get<HTMLInputElement>('[aria-label="第 1 行实盘数量"]').element.value).toBe('9')
  })

  it('marks the specific changed batch and blocks posting until the ledger is refreshed', async () => {
    http.get.mockResolvedValue({
      data: { ...fixture(true, true), counts: [{ ...count, changed_batch_ids: [batch.id] }] },
    })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.get('tr[data-changed=true]').text()).toContain('账面已变化')
    expect(button(dialog, '确认过账').attributes('disabled')).toBeDefined()
    expect(button(dialog, '更新账面并重盘')).toBeDefined()
    expect(http.post).not.toHaveBeenCalled()
  })

  it('opens a focused cancel action separately from everyday count inputs and preserves draft on return', async () => {
    http.get.mockResolvedValue({ data: fixture(true, true) })
    const body = await open(SemiStocktake)
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(button(dialog, '确认取消')).toBeUndefined()
    expect(dialog.find('[aria-label="查找转交对象"]').exists()).toBe(false)
    await dialog.get('[aria-label="第 1 行实盘数量"]').setValue('9')
    await button(dialog, '其他办理').trigger('click')
    await flushPromises()
    await button(dialog, '取消盘点').trigger('click')
    await flushPromises()
    expect(dialog.find('[aria-label="第 1 行实盘数量"]').exists()).toBe(false)
    expect(button(dialog, '确认取消').attributes('disabled')).toBeDefined()
    expect(dialog.get('[aria-label="取消原因"]').element).toBe(document.activeElement)
    await dialog.get('[aria-label="取消原因"]').setValue('虚构取消依据')
    expect(button(dialog, '确认取消').attributes('disabled')).toBeUndefined()
    await button(dialog, '返回实盘').trigger('click')
    await flushPromises()
    expect(dialog.get<HTMLInputElement>('[aria-label="第 1 行实盘数量"]').element.value).toBe('9')
    expect(http.post).not.toHaveBeenCalled()
  })

  it('uses public count numbers in API paths and withholds all write controls from readers', async () => {
    http.get.mockResolvedValue({ data: fixture(false, false) })
    const body = await open(SemiStocktake)
    expect(button(body, '新建盘点单')).toBeUndefined()
    await body.get('[data-count-number]').trigger('click')
    await flushPromises()
    const dialog = body.get('[role=dialog]')
    expect(dialog.find('input').exists()).toBe(false)
    expect(button(dialog, '更新账面并重盘')).toBeUndefined()
    expect(button(dialog, '保存实盘草稿')).toBeUndefined()
    expect(button(dialog, '确认过账')).toBeUndefined()
    expect(api.workspace).toBeDefined()
    expect(http.post).not.toHaveBeenCalled()
  })
  it('identifies same-label batches by part and original paper row through filtering and count selection', async () => {
    const batches = ['左耳', '右耳', '左耳'].map((part, i) => ({
      ...batch,
      id: 'B-' + i,
      item_code: i === 1 ? 'PT-02' : 'PT-01',
      item_name: '配套耳片',
      source_no: 'RK-1204',
      semi_origin: { line: '00' + (i + 1), automatic: i === 2, part },
    }))
    http.get.mockResolvedValue({ data: { ...fixture(true, false), batches, counts: [] } })
    const body = await open(SemiStocktake)
    await button(body, '新建盘点单').trigger('click')
    const search = body.get('[aria-label="查找盘点批次"]')
    await search.setValue('右耳 ＲＫ－１２０４')
    expect(body.text()).toContain('行 002')
    expect(body.text()).not.toContain('左耳')
    await body.get('[aria-label="选择本页盘点批次"]').setValue(true)
    await search.setValue('左耳 003')
    expect(body.text()).toContain('序号 003')
    expect(body.text()).not.toContain('行 003')
    expect(body.text()).toContain('隐藏 1')
    await button(body, '查看已选').trigger('click')
    expect(body.text()).toContain('右耳')
    expect(body.text()).not.toContain('左耳')
    expect(body.find('[aria-label="查找盘点批次"]').exists()).toBe(false)
    await button(body, '返回筛选结果').trigger('click')
    expect(body.text()).toContain('序号 003')
    expect(http.post).not.toHaveBeenCalled()
  })

  it('keeps selections across pages, shows hidden scope and returns to the remaining page after removing its last selected row', async () => {
    const batches = Array.from({ length: 31 }, (_, i) => ({
      ...batch,
      id: 'CASE-' + i,
      lot: 'ROW-' + String(i + 1).padStart(3, '0'),
    }))
    http.get.mockResolvedValue({ data: { ...fixture(true, false), batches, counts: [] } })
    const body = await open(SemiStocktake)
    expect(body.find('[aria-label="选择本页盘点批次"]').exists()).toBe(false)
    await button(body, '新建盘点单').trigger('click')
    await body.get('[aria-label="选择本页盘点批次"]').setValue(true)
    await button(body, '下一页').trigger('click')
    await body.get('[aria-label="选择本页盘点批次"]').setValue(true)
    expect(body.text()).toContain('已选 31 个批次')
    expect(body.text()).toContain('隐藏 30')
    await button(body, '查看已选').trigger('click')
    await button(body, '下一页').trigger('click')
    await body.get('[aria-label="选择本页盘点批次"]').setValue(false)
    await flushPromises()
    expect(body.text()).toContain('已选 30 个批次')
    expect(body.text()).toContain('ROW-001')
    await button(body, '清空选择').trigger('click')
    expect(body.text()).toContain('已选 0 个批次')
    expect(http.post).not.toHaveBeenCalled()
  })

  it('discards an in-flight carried selection when the authenticated reader changes before the old response arrives', async () => {
    let complete: (value: unknown) => void = () => {}
    const old = new Promise((resolve) => {
      complete = resolve
    })
    history.replaceState({ ...history.state, semiCountSelection: [batch.id], semiCountOwner: 'test-warehouse' }, '')
    http.get
      .mockImplementationOnce(() => old)
      .mockResolvedValue({ data: { ...fixture(true, false), counts: [], batches: [] } })
    const body = await open(SemiStocktake)
    const auth = useAuthStore()
    auth.currentUser = { id: 'new-warehouse' } as NonNullable<typeof auth.currentUser>
    await flushPromises()
    complete({ data: fixture(true, false) })
    await flushPromises()
    expect(body.text()).toContain('库存盘点记录')
    expect(body.find('[aria-label="选择盘点批次"]').exists()).toBe(false)
    expect(body.text()).not.toContain('PD-20261126-01')
    expect(history.state.semiCountSelection).toEqual([])
    expect(http.post).not.toHaveBeenCalled()
  })
})
