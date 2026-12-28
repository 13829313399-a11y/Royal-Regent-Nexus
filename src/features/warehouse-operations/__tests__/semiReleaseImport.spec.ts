import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'
import SemiReleaseImport from '../SemiReleaseImport.vue'
import { http } from '@/lib/http'

vi.mock('@/lib/http', () => ({
  http: { get: vi.fn(), postForm: vi.fn() },
  getApiErrorMessage: () => '导入失败，请核对',
}))

const permissions = (can_operate: boolean) => ({ data: { can_operate, batches: [], catalog: [] } })
const row = {
  row_number: 3,
  action: 'NEW',
  errors: [],
  references: { 入库数: '原表公式' },
  data: {
    source_no: 'FC-01',
    source_line: '01',
    production_no: '0005',
    item_code: '00012',
    item_name: '打样车衣',
    part: '头',
    label_code: '001',
    process_state: '车缝完成',
    unit: '件',
    quantity: '2.25',
    business_date: '2026-11-26',
    due_date: '',
    source_department: '',
    contract_no: '',
    style_no: '',
    processor_name: '',
  },
}
const ready = {
  data: {
    filename: '放产.xls',
    sheet: '放产明细',
    rows: [row],
    token: 'test-token',
    new_count: 1,
    skip_count: 0,
    error_count: 0,
  },
}

async function screen(writer: boolean) {
  vi.mocked(http.get).mockResolvedValue(permissions(writer))
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', component: { template: '<div />' } }],
  })
  await router.push('/')
  const wrapper = mount(SemiReleaseImport, { global: { plugins: [router] } })
  await flushPromises()
  return wrapper
}

afterEach(() => {
  vi.clearAllMocks()
})

describe('半成品放产导入', () => {
  it('真实 FormData 送文件与默认资料，原请求重试复用文件和确认凭据', async () => {
    const mock = vi.mocked(http.postForm)
    mock
      .mockResolvedValueOnce(ready)
      .mockRejectedValueOnce(new Error('连接中断'))
      .mockResolvedValueOnce({
        data: { new_count: 1, skip_count: 0 },
      })
    const wrapper = await screen(true)
    const field = wrapper.get<HTMLInputElement>('[aria-label="放产文件"]')
    const file = new File(['workbook'], '放产.xls')
    Object.defineProperty(field.element, 'files', { value: [file] })
    await field.trigger('change')
    await wrapper.get('[aria-label="默认放产来源单号"]').setValue('FC-01')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(mock).toHaveBeenNthCalledWith(1, '/warehouse-operations/semi/release-imports/preview', expect.any(FormData))
    const preview = mock.mock.calls[0]![1] as FormData
    expect(preview.get('file')).toBe(file)
    expect(preview.get('source_no')).toBe('FC-01')
    expect(wrapper.text()).toContain('00012')
    expect(wrapper.text()).toContain('原表公式')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '确认导入')!
      .trigger('click')
    await flushPromises()
    const command = mock.mock.calls[1]![1] as FormData
    expect(mock.mock.calls[1]![0]).toBe('/warehouse-operations/semi/release-imports/apply')
    expect(command.get('token')).toBe('test-token')
    expect(command.get('request_id')).toBeTruthy()
    expect(command.get('file')).toBe(file)
    expect(field.attributes()).toHaveProperty('disabled')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === '用原内容重试')!
      .trigger('click')
    await flushPromises()
    expect(mock.mock.calls[2]![1]).toBe(command)
    expect(wrapper.text()).toContain('导入完成')
    wrapper.unmount()
  })

  it('混合批次只存新增，直接交代未办条数与原行错误', async () => {
    const mock = vi.mocked(http.postForm)
    const item = { row_number: 3, action: 'ERROR', applied: false, errors: ['计划数量必须为正数'] }
    mock
      .mockResolvedValueOnce({ data: { ...ready.data, error_count: 1 } })
      .mockResolvedValueOnce({ data: { new_count: 1, skip_count: 0, unprocessed_count: 1, rows: [item] } })
      .mockResolvedValueOnce({ data: { ...ready.data, new_count: 0, error_count: 1, skip_count: 1 } })
    const w = await screen(true)
    const field = w.get<HTMLInputElement>('[aria-label="放产文件"]')
    Object.defineProperty(field.element, 'files', { value: [new File(['workbook'], '两条计划.xlsx')] })
    await field.trigger('change')
    await w.get('form').trigger('submit')
    await flushPromises()
    await w
      .findAll('button')
      .find((b) => b.text() === '确认导入')!
      .trigger('click')
    await flushPromises()
    const result = w.get('.import-feedback').text()
    expect(result).toContain('新增放产 1 条')
    expect(result).toContain('另有 1 条未办理')
    expect(result).toContain('原表第 3 行，计划数量必须为正数')
    expect(
      w
        .findAll('button')
        .find((b) => b.text() === '无新增可导入')!
        .attributes(),
    ).toHaveProperty('disabled')
    w.unmount()
  })

  it('有错误时不能确认，纯只读只显示历史批次', async () => {
    const mock = vi.mocked(http.postForm)
    mock.mockResolvedValueOnce({
      data: {
        ...ready.data,
        error_count: 1,
        new_count: 0,
        rows: [{ ...row, action: 'ERROR', errors: ['请填写计划数量'] }],
      },
    })
    const writer = await screen(true)
    const field = writer.get<HTMLInputElement>('[aria-label="放产文件"]')
    Object.defineProperty(field.element, 'files', { value: [new File(['workbook'], '放产.xlsx')] })
    await field.trigger('change')
    await writer.get('form').trigger('submit')
    await flushPromises()
    expect(
      writer
        .findAll('button')
        .find((button) => button.text() === '无新增可导入')!
        .attributes(),
    ).toHaveProperty('disabled')
    expect(writer.text()).toContain('请填写计划数量')
    writer.unmount()
    const viewer = await screen(false)
    expect(viewer.find('input[type=file]').exists()).toBe(false)
    expect(viewer.text()).not.toContain('确认导入')
    expect(viewer.text()).toContain('历史导入批次')
    viewer.unmount()
  })

  it('never carries a change approval or a missing-cell default to a different file with the same row number', async () => {
    const change = {
      ...row,
      row_number: 4,
      action: 'CHANGE',
      before_quantity: '2',
      received: '0',
      notice: '计划单独变更',
    }
    const preview = { ...ready.data, rows: [change], new_count: 0, change_count: 1 }
    vi.mocked(http.postForm)
      .mockResolvedValueOnce({ data: preview })
      .mockResolvedValueOnce({ data: { ...preview, filename: '另一批.xlsx', token: 'next' } })
    const w = await screen(true)
    const f = w.get<HTMLInputElement>('[aria-label="放产文件"]')
    async function select(name: string) {
      Object.defineProperty(f.element, 'files', { value: [new File(['a'], name)], configurable: true })
      await f.trigger('change')
      await w.get('form').trigger('submit')
      await flushPromises()
    }
    const basis = () =>
      w
        .findAll('label')
        .find((l) => l.text().includes('正式变更依据'))!
        .get('input')
    const source = w.get<HTMLInputElement>('[aria-label="默认放产来源单号"]')
    await source.setValue('FC-01')
    await select('放产.xls')
    await basis().setValue('仅用于第一张表')
    expect(source.element.value).toBe('FC-01')
    await select('另一批.xlsx')
    expect(basis().element.value).toBe('')
    expect(source.element.value).toBe('')
    expect(
      w
        .findAll('button')
        .find((b) => b.text() === '仅确认该行变更')!
        .attributes(),
    ).toHaveProperty('disabled')
    expect(
      w
        .findAll('button')
        .find((b) => b.text() === '无新增可导入')!
        .attributes(),
    ).toHaveProperty('disabled')
    w.unmount()
  })

  it('imports only valid new rows with errors retained and makes a separate evidence-confirmed change', async () => {
    const m = vi.mocked(http.postForm)
    const change = {
      ...row,
      row_number: 4,
      action: 'CHANGE',
      before_quantity: '2',
      received: '0',
      notice: '计划单独变更',
    }
    const bad = { ...row, row_number: 5, action: 'ERROR', errors: ['缺计划数量'] }
    m.mockResolvedValueOnce({ data: { ...ready.data, rows: [row, change, bad], change_count: 1, error_count: 1 } })
      .mockResolvedValueOnce({ data: { new_count: 1, skip_count: 0, change_count: 0, unprocessed_count: 2 } })
      .mockResolvedValueOnce({
        data: {
          ...ready.data,
          token: 'next-token',
          rows: [change, bad],
          new_count: 0,
          change_count: 1,
          error_count: 1,
        },
      })
      .mockResolvedValueOnce({ data: { new_count: 0, skip_count: 0, change_count: 1, unprocessed_count: 1 } })
      .mockResolvedValueOnce({ data: { ...ready.data, rows: [bad], new_count: 0, error_count: 1 } })
    const w = await screen(true)
    const f = w.get<HTMLInputElement>('[aria-label="放产文件"]')
    const file = new File(['mixed'], 'mixed.xlsx')
    Object.defineProperty(f.element, 'files', { value: [file] })
    await f.trigger('change')
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(
      w
        .findAll('button')
        .find((b) => b.text() === '确认导入')!
        .attributes('disabled'),
    ).toBeUndefined()
    expect(
      w
        .findAll('button')
        .find((b) => b.text() === '仅确认该行变更')!
        .attributes(),
    ).toHaveProperty('disabled')
    await w
      .findAll('button')
      .find((b) => b.text() === '确认导入')!
      .trigger('click')
    await flushPromises()
    const first = m.mock.calls[1]![1] as FormData
    expect(first.get('phase')).toBe('NEW')
    expect(first.get('selected_row')).toBeNull()
    expect(w.text()).toContain('缺计划数量')
    const evidence = w
      .findAll('label')
      .find((l) => l.text().includes('正式变更依据'))!
      .get('input')
    await evidence.setValue('V2原正式单')
    await w
      .findAll('button')
      .find((b) => b.text() === '仅确认该行变更')!
      .trigger('click')
    await flushPromises()
    const second = m.mock.calls[3]![1] as FormData
    expect(second.get('phase')).toBe('CHANGE')
    expect(second.get('selected_row')).toBe('4')
    expect(second.get('token')).toBe('next-token')
    expect(second.get('evidence')).toBe('V2原正式单')
    expect(second.get('file')).toBe(file)
    w.unmount()
  })
})

it('keeps optional default source fields available and preserves them when collapsing the section', async () => {
  const w = await screen(true)
  const detail = w.get('details.semi-import-optional')
  expect(detail.attributes('open')).toBeUndefined()
  ;(detail.element as HTMLDetailsElement).open = true
  await w.get('[aria-label="默认放产来源单号"]').setValue('000012')
  ;(detail.element as HTMLDetailsElement).open = false
  expect((w.get('[aria-label="默认放产来源单号"]').element as HTMLInputElement).value).toBe('000012')
  expect(w.find('[aria-label="放产文件"]').exists()).toBe(true)
  w.unmount()
})
