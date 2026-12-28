import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import CartonHuakangBScheduleDialog from '../CartonHuakangBScheduleDialog.vue'

const download = vi.hoisted(() => vi.fn())
const list = vi.hoisted(() => vi.fn())
const release = vi.hoisted(() => vi.fn())
const prepare = vi.hoisted(() => vi.fn())
const read = vi.hoisted(() => vi.fn())
const remap = vi.hoisted(() => vi.fn())
const confirm = vi.hoisted(() => vi.fn())
vi.mock('@/api/cartonHuakangBSchedule', () => ({
  listHuakangBEvidence: list, releaseHuakangBPreview: release, prepareHuakangBHeyuan: prepare, downloadHuakangBHeyuan: download,
  previewHuakangBSchedule: read, mapHuakangBSchedule: remap, confirmHuakangBSchedule: confirm,
}))

const data = new Blob(['workbook'])
const demo = { as_of_date: '2026-12-15', fingerprint: 'a', source_sheet: '华康B', customers: [],
  active_count: 3, history_count: 0, mapping: [], customer_count: 1, unresolved_count: 0 }

beforeEach(() => {
  vi.resetAllMocks()
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2026-12-16T00:00:00Z'))
  prepare.mockResolvedValue(data)
  read.mockResolvedValue({ id: 'selected', preview: demo })
  confirm.mockResolvedValue({ preview: demo, batches: [] })
})

afterEach(() => { vi.useRealTimers() })

function dialog(origin: 'business' | 'warehouse' = 'business') {
  return mount(CartonHuakangBScheduleDialog, {
    props: { origin },
    global: { stubs: { CartonOrderDetailDialog: { template: '<div><slot/><slot name="footer"/></div>' } } },
  })
}

async function pick(wrapper: ReturnType<typeof dialog>, name: string) {
  const input = wrapper.get('input[type=file]')
  const file = new File(['file'], name)
  Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
  await input.trigger('change')
  await flushPromises()
  return file
}

function button(wrapper: ReturnType<typeof dialog>, name: string) {
  const found = wrapper.findAll('button').find(b => b.text() === name)
  if (!found) throw new Error('Missing action ' + name + ' in ' + wrapper.text())
  return found
}

it('shows every matched customer when switching from a filtered receipt to a resolved one', async () => {
  const matched = { source_customer: 'AA', customer_name: '客户甲', state: 'MAPPED', active_count: 1, history_count: 0 }
  const open = { ...matched, source_customer: '简称', state: 'UNMATCHED', customer_name: '', source_rows: [5], history_rows: [] }
  const base = { as_of_date: '2026-12-03', filename: '排期.xlsx', active_count: 2, history_count: 0, customer_count: 1 }
  list.mockResolvedValue([
    { ...base, record_id: 'old', unresolved_count: 1, mapping: [matched, open] },
    { ...base, record_id: 'new', unresolved_count: 0, mapping: [matched], batches: [{}],
      ledger: { created: 1, updated: 0, unchanged: 0 } },
  ])
  const wrapper = mount(CartonHuakangBScheduleDialog, {
    props: { origin: 'business' },
    global: { stubs: { CartonOrderDetailDialog: { template: '<div><slot/><slot name="footer"/></div>' } } },
  })
  await wrapper.findAll('button').find(b => b.text() === '查看我的导入记录')!.trigger('click')
  await flushPromises()
  const select = wrapper.get('select[aria-label="我的导入记录"]')
  await select.setValue('old')
  await wrapper.get('input[type="checkbox"]').setValue(true)
  expect(wrapper.text()).not.toContain('客户甲')
  await select.setValue('new')
  expect(wrapper.find('input[type="checkbox"]').exists()).toBe(false)
  expect(wrapper.text()).toContain('客户甲')
  expect(wrapper.text()).toContain('纸箱仓已收到 1 个客户批次')
  wrapper.unmount()
})

it('exports the original from a read-only business account without a version date or confirmation', async () => {
  const wrapper = mount(CartonHuakangBScheduleDialog, {
    props: { origin: 'business', readOnly: true },
    global: { stubs: { CartonOrderDetailDialog: { template: '<div><slot/><slot name="footer"/></div>' } } },
  })
  const file = new File(['native'], 'Justplay.xlsx')
  const input = wrapper.get('input[type=file]')
  Object.defineProperty(input.element, 'files', { value: [file] })
  await input.trigger('change')
  await flushPromises()
  expect(prepare).toHaveBeenCalledWith(file, expect.any(AbortSignal))
  expect(read).not.toHaveBeenCalled()
  expect(download).not.toHaveBeenCalled()
  await wrapper.get('button').trigger('click')
  expect(download).toHaveBeenCalledWith(data, file.name)
  expect(wrapper.text()).toContain('本次下载未写入台账或纸箱仓')
  expect(wrapper.find('input[type=date]').exists()).toBe(false)
  expect(wrapper.find('button[type=submit]').exists()).toBe(false)
  expect(wrapper.emitted('imported')).toBeUndefined()
  wrapper.unmount()
})

it('publishes and downloads the same dated original in one action, never on selection or re-download', async () => {
  const wrapper = dialog()
  const file = await pick(wrapper, '排货报表(截数期)2026-12-15(1).xlsx')
  expect(read).toHaveBeenCalledWith(file, 'business', '2026-12-15', expect.any(AbortSignal), expect.any(Object))
  expect(prepare).toHaveBeenCalledWith('selected', expect.any(AbortSignal))
  expect(wrapper.text()).toContain('河源统一表已就绪')
  await wrapper.get('form').trigger('submit')
  expect(confirm).not.toHaveBeenCalled()
  expect(download).not.toHaveBeenCalled()
  expect(wrapper.text()).not.toContain('下载河源统一表')
  expect(wrapper.text()).not.toContain('确认入账并同步纸箱仓')
  expect(prepare).toHaveBeenCalledTimes(1)
  expect(wrapper.emitted('imported')).toBeUndefined()
  remap.mockResolvedValue({ ...demo, as_of_date: '2026-12-16', fingerprint: 'b' })
  await wrapper.get('input[type=date]').setValue('2026-12-16')
  await flushPromises()
  expect(remap).toHaveBeenCalledWith('selected', {}, expect.any(AbortSignal), '2026-12-16')
  expect(read).toHaveBeenCalledTimes(1)
  expect(confirm).not.toHaveBeenCalled()
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(confirm).toHaveBeenCalledWith('selected', 'b', {}, expect.any(AbortSignal), '2026-12-16')
  expect(wrapper.emitted('imported')).toHaveLength(1)
  expect(download).toHaveBeenCalledWith(data, file.name)
  expect(download).toHaveBeenCalledTimes(1)
  expect(wrapper.text()).not.toContain('本次下载未写入台账')
  await button(wrapper, '再次下载').trigger('click')
  expect(prepare).toHaveBeenCalledTimes(1)
  expect(confirm).toHaveBeenCalledTimes(1)
  expect(download).toHaveBeenCalledTimes(2)
  wrapper.unmount()
})

it.each(['排期.xlsx', '表20260230.xlsx', '未来20270101.xlsx', '2026年12月3日-2026年12月15日.xlsx'])('allows download but no confirmation with unclear date %s', async name => {
  read.mockResolvedValue({ id: 'no-date', preview: { ...demo, as_of_date: '' } })
  const wrapper = dialog()
  await pick(wrapper, name)
  expect((wrapper.get('input[type=date]').element as HTMLInputElement).value).toBe('')
  expect(button(wrapper, '生成河源统一表').attributes('disabled')).toBeDefined()
  await button(wrapper, '下载河源统一表').trigger('click')
  expect(download).toHaveBeenCalledOnce()
  expect(confirm).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('does not show a previous workbook after replacement, including late completions', async () => {
  let finish!: (b: Blob) => void
  prepare.mockReturnValueOnce(new Promise<Blob>(resolve => { finish = resolve }))
  const wrapper = dialog()
  await pick(wrapper, '2026年12月15日.xlsx')
  expect(wrapper.text()).toContain('正在生成河源统一表')
  read.mockResolvedValue({ id: 'item', preview: { ...demo, source_sheet: undefined, as_of_date: '' } })
  await pick(wrapper, 'ITEM.xlsx')
  finish(data)
  await flushPromises()
  expect(wrapper.text()).toContain('已识别统一 ITEM 表')
  expect(wrapper.text()).not.toContain('下载河源统一表')
  expect((wrapper.get('input[type=date]').element as HTMLInputElement).value).toBe('')
  expect(prepare).toHaveBeenCalledOnce()
  wrapper.unmount()
})

it('ignores a stale preview and retries workbook conversion without a second upload', async () => {
  let finish!: (a: unknown) => void
  read.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  prepare.mockRejectedValueOnce(new Error('转换服务繁忙'))
  const wrapper = dialog()
  await pick(wrapper, '旧表20261214.xlsx')
  await pick(wrapper, '新表20261215.xlsx')
  finish({ id: 'old', preview: { ...demo, source_sheet: undefined } })
  await flushPromises()
  expect(prepare).toHaveBeenCalledTimes(1)
  await button(wrapper, '重试转换').trigger('click')
  await flushPromises()
  expect(read).toHaveBeenCalledTimes(2)
  expect(prepare).toHaveBeenLastCalledWith('selected', expect.any(AbortSignal))
  expect(button(wrapper, '生成河源统一表').attributes('disabled')).toBeUndefined()
  expect(confirm).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('retains manual preview and date requirements in the warehouse', async () => {
  const wrapper = dialog('warehouse')
  await pick(wrapper, '20261215.xlsx')
  expect(read).not.toHaveBeenCalled()
  expect(button(wrapper, '预览客户归属').attributes('disabled')).toBeDefined()
  await wrapper.get('input[type=date]').setValue('2026-12-15')
  await button(wrapper, '预览客户归属').trigger('click')
  await flushPromises()
  expect(read).toHaveBeenCalledOnce()
  expect(prepare).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('确认并分批导入')
  wrapper.unmount()
})

it('converts an accepted original even when the customer lookup fails and releases its own task', async () => {
  const wrapper = dialog()
  read.mockImplementationOnce((_file, _origin, _day, _signal, task) => {
    task.started('accepted')
    return Promise.reject(new Error('请核实同一 SO 的重复明细'))
  })
  await pick(wrapper, '排期20261215.xlsx')
  expect(prepare).toHaveBeenCalledWith('accepted', expect.any(AbortSignal))
  expect(wrapper.text()).toContain('下载河源统一表')
  await button(wrapper, '重新识别').trigger('click')
  await flushPromises()
  expect(read.mock.calls[1][4].id).toBe('accepted')
  expect(prepare).toHaveBeenCalledOnce()
  await pick(wrapper, '新表.xlsx')
  expect(release).toHaveBeenCalledWith('accepted')
  wrapper.unmount()
})

it('clears an expired task and requires a new review after a date error', async () => {
  read.mockImplementationOnce((_file, _origin, _day, _signal, task) => {
    task.started('orig')
    return Promise.resolve({ id: 'orig', preview: demo })
  })
  const wrapper = dialog()
  await pick(wrapper, '20261215.xlsx')
  remap.mockRejectedValueOnce({ response: { status: 410 } })
  await wrapper.get('input[type=date]').setValue('2026-12-14')
  await flushPromises()
  expect(release).toHaveBeenCalledWith('orig')
  expect(wrapper.text()).not.toContain('生成河源统一表')
  await button(wrapper, '重新识别').trigger('click')
  await flushPromises()
  expect(read.mock.calls[1][4].id).toBeUndefined()
  expect(confirm).not.toHaveBeenCalled()
  wrapper.unmount()
})


it('shows JP changes before confirming without alias overrides', async () => {
  read.mockResolvedValue({ id: 'jp', preview: {
    ...demo, jp_customer: 'JP', jp_complete: true, section_counts: { '华康B': 3, '取消单': 1 },
    mapping: [{ source_customer: 'WM', customer_name: 'JP', state: 'MAPPED' }],
    jp_changes: { holds: { old: 'SO-1 · 300 箱 → 75 箱' }, inspected: 2, changed: ['包装版本'], cancelled: ['SO-2'], restored: [] },
  } })
  const wrapper = dialog()
  await pick(wrapper, 'JP-20261215.xlsx')
  expect(wrapper.text()).toContain('整份归属 JP')
  expect(wrapper.text()).toContain('转已验货 2 条')
  expect(wrapper.text()).toContain('300 箱 → 75 箱')
  expect(wrapper.text()).not.toContain('WM')
  await button(wrapper, '查看原表客名').trigger('click')
  expect(wrapper.text()).toContain('WM')
  expect(confirm).not.toHaveBeenCalled()
  expect(button(wrapper, '生成河源统一表').attributes('disabled')).toBeDefined()
  await wrapper.get('input[type=checkbox]').setValue(true)
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(download).toHaveBeenCalledOnce()
  expect(confirm).toHaveBeenCalledWith('jp', 'a', {}, expect.any(AbortSignal), '2026-12-15')
  wrapper.unmount()
})

it('does not publish before conversion succeeds, or download before the server returns a receipt', async () => {
  let finish!: (blob: Blob) => void
  let commit!: (result: unknown) => void
  prepare.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  confirm.mockReturnValueOnce(new Promise(resolve => { commit = resolve }))
  const wrapper = dialog()
  await pick(wrapper, 'JP-20261215.xlsx')
  expect(button(wrapper, '正在准备统一表…').attributes('disabled')).toBeDefined()
  expect(confirm).not.toHaveBeenCalled()
  finish(data)
  await flushPromises()
  const submit = button(wrapper, '生成河源统一表')
  await Promise.all([submit.trigger('click'), submit.trigger('click')])
  expect(confirm).toHaveBeenCalledOnce()
  expect(download).not.toHaveBeenCalled()
  expect(wrapper.get('input[type=file]').attributes('disabled')).toBeDefined()
  commit({ preview: { ...demo, ledger: { created: 3, updated: 0, unchanged: 0 } }, batches: [{}] })
  await flushPromises()
  expect(wrapper.text()).toContain('纸箱仓已收到 1 个客户批次')
  expect(download).toHaveBeenCalledOnce()
  expect(wrapper.emitted('imported')).toHaveLength(1)
  wrapper.unmount()
})

it('keeps conversion failures separate from submission and can retry the same original', async () => {
  prepare.mockRejectedValueOnce(new Error('转换中断'))
  const wrapper = dialog()
  await pick(wrapper, 'JP-20261215.xlsx')
  expect(button(wrapper, '生成河源统一表').attributes('disabled')).toBeDefined()
  expect(download).not.toHaveBeenCalled()
  await button(wrapper, '重试转换').trigger('click')
  await flushPromises()
  expect(confirm).not.toHaveBeenCalled()
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(read).toHaveBeenCalledOnce()
  expect(confirm).toHaveBeenCalledOnce()
  expect(download).toHaveBeenCalledOnce()
  wrapper.unmount()
})

it('retries an interrupted submission without downloading early or re-uploading the file', async () => {
  confirm.mockRejectedValueOnce(new Error('连接中断'))
  const wrapper = dialog()
  await pick(wrapper, 'JP-20261215.xlsx')
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(wrapper.emitted('imported')).toBeUndefined()
  expect(download).not.toHaveBeenCalled()
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(read).toHaveBeenCalledOnce()
  expect(prepare).toHaveBeenCalledOnce()
  expect(confirm.mock.calls.map(call => call.slice(0, 2))).toEqual([['selected', 'a'], ['selected', 'a']])
  expect(download).toHaveBeenCalledOnce()
  wrapper.unmount()
})

it('keeps the receipt when the browser blocks a download and retries only the local file', async () => {
  const wrapper = dialog()
  download.mockImplementationOnce(() => { throw new Error('download failed') })
  const file = await pick(wrapper, 'JP-20261215.xlsx')
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('入账和同步已完成')
  expect(wrapper.emitted('imported')).toHaveLength(1)
  await button(wrapper, '重新下载').trigger('click')
  expect(download).toHaveBeenLastCalledWith(data, file.name)
  expect(download).toHaveBeenCalledTimes(2)
  expect(confirm).toHaveBeenCalledOnce()
  expect(wrapper.text()).not.toContain('下载未启动')
  wrapper.unmount()
})

it('does not manufacture another download for an already unified ITEM workbook', async () => {
  read.mockResolvedValueOnce({ id: 'item', preview: { ...demo, source_sheet: undefined } })
  const wrapper = dialog()
  await pick(wrapper, 'ITEM-20261215.xlsx')
  await button(wrapper, '确认入账并同步纸箱仓').trigger('click')
  await flushPromises()
  expect(confirm).toHaveBeenCalledOnce()
  expect(prepare).not.toHaveBeenCalled()
  expect(download).not.toHaveBeenCalled()
  wrapper.unmount()
})

it.each([{ jp_complete: false }, { held_items: ['需核实子货号'] }, { unresolved_count: 1 }])(
  'limits the exception acknowledgement to the exact reviewed plan %o', async issue => {
    const plan = { ...demo, ...issue }
    read.mockResolvedValueOnce({ id: 'review', preview: plan })
    const wrapper = dialog()
    await pick(wrapper, 'JP-20261215.xlsx')
    const accept = () => wrapper.findAll('label').find(l => l.text().includes('我已核对异常'))!.get('input')
    expect(button(wrapper, '生成河源统一表').attributes('disabled')).toBeDefined()
    await accept().setValue(true)
    expect(button(wrapper, '生成河源统一表').attributes('disabled')).toBeUndefined()
    remap.mockResolvedValueOnce({ ...plan, as_of_date: '2026-12-16', fingerprint: 'new' })
    await wrapper.get('input[type=date]').setValue('2026-12-16')
    await flushPromises()
    expect((accept().element as HTMLInputElement).checked).toBe(false)
    expect(button(wrapper, '生成河源统一表').attributes('disabled')).toBeDefined()
    expect(confirm).not.toHaveBeenCalled()
    wrapper.unmount()
  })

it('discards stale data on version conflict, including the already prepared workbook', async () => {
  const wrapper = dialog()
  const fresh = new Blob(['fresh'])
  confirm.mockRejectedValueOnce({ response: { status: 409 } })
  prepare.mockResolvedValueOnce(data).mockResolvedValueOnce(fresh)
  const file = await pick(wrapper, 'JP-20261215.xlsx')
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(download).not.toHaveBeenCalled()
  await button(wrapper, '重新识别').trigger('click')
  await flushPromises()
  await button(wrapper, '生成河源统一表').trigger('click')
  await flushPromises()
  expect(download).toHaveBeenCalledOnce()
  expect(download).toHaveBeenCalledWith(fresh, file.name)
  wrapper.unmount()
})
