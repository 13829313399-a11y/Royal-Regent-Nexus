import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import CartonScheduleSourceDialog from '@/components/CartonScheduleSourceDialog.vue'
import CartonQuickAssetLibrary from '@/components/CartonQuickAssetLibrary.vue'
import { cartonScheduleMarksApi } from '@/api/cartonScheduleMarks'
import { http } from '@/lib/http'

const read = vi.spyOn(http, 'get')
const old = { batch_id: 'old', source_sheet: '原表', source_row: 12 }
const target = { batch_id: 'new', source_sheet: '新版', source_row: 57 }
const rows = [
  { ...old, contract_no: 'CT-123', item_no: 'I-01', quantity: 72, source_inspection_window: '12/14待定' },
  { source_sheet: '另一页', source_row: 12, contract_no: 'CT-123', item_no: 'I-02', quantity: 90 },
]

function mountSource(props: { sheet?: string; row?: number; candidateSearch?: string; canReadMarks?: boolean }) {
  return mount(CartonScheduleSourceDialog, {
    props: { factoryId: 'huaxing', batchId: 'old', ...props },
    global: { stubs: { CartonOrderDetailDialog: { template: '<div><slot /></div>' }, CartonQuickAssetLibrary: true } },
  })
}

describe('read-only original schedule history', () => {
  beforeEach(() => { read.mockReset() })

  it('opens a single original batch, separates original values from the replacement, and resolves another original row', async () => {
    const location = { status: 'SUPERSEDED', factory_id: 'huaxing', target, requested: old,
      version: 'v2', offset: 50, page: 2, filename: 'replacement.xlsx', queue: 'FUTURE' }
    read.mockResolvedValueOnce({ data: {
      status: 'CONFIRMED', import_type: 'WEEKLY_SCHEDULE', created_at: '2026-12-08', original_filename: 'old.xlsx',
      parse_summary: { rows, row_evidence: [{ field_notes: { inspection_window: '验货期需核对原文' } }] },
    } }).mockResolvedValueOnce({ data: { status: 'SUPERSEDED', location } })
      .mockResolvedValueOnce({ data: { status: 'UNBOUND' } })
    const view = mountSource({ sheet: '原表', row: 12 })
    await flushPromises()
    expect(read.mock.calls[0]?.[0]).toBe('/carton-procurement/schedule-history/old')
    expect(read.mock.calls[1]?.[1]?.params).toMatchObject(old)
    expect(view.text()).toContain('12/14待定')
    expect(view.text()).toContain('验货期需核对原文')
    expect(view.text()).toContain('有效新版覆盖')
    expect(view.emitted('locate')).toBeUndefined()
    await view.findAll('button').find(button => button.text() === '查看新版排期')!.trigger('click')
    expect(view.emitted('locate')?.[0]).toEqual([location])
    await view.get('select').setValue('另一页')
    await view.findAll('button').find(button => button.text().includes('另一页 · 第 12 行'))!.trigger('click')
    await flushPromises()
    expect(read.mock.calls).toHaveLength(3)
    expect(read.mock.calls.at(-1)?.[1]?.params).toMatchObject({ ...old, source_sheet: '另一页' })
    expect(view.text()).toContain('未绑定本厂客户')
    view.unmount()
  })

  it('shows all matching original candidates without picking one in a withdrawn reminder batch', async () => {
    read.mockResolvedValueOnce({ data: {
      status: 'REJECTED', import_type: 'INSPECTION_SCHEDULE', created_at: '2026-12-08',
      parse_summary: { rows: rows.map(row => ({ ...row, required_delivery_date: '2026-12-09', order_no: 'ORDER-1' })) },
    } })
    const view = mountSource({ candidateSearch: 'CT-123' })
    await flushPromises()
    expect(view.text()).toContain('2 条本批候选')
    expect(view.find('h3').exists()).toBe(false)
    await view.findAll('button').find(button => button.text().includes('原表 · 第 12 行'))!.trigger('click')
    expect(view.text()).toContain('ORDER-1')
    expect(view.text()).toContain('2026-12-09')
    expect(view.text()).toContain('批次已撤销')
    expect(read).toHaveBeenCalledTimes(1)
    view.unmount()
  })

  it('keeps malformed inspection evidence readable and accepts numerical source identifiers', async () => {
    read.mockResolvedValueOnce({ data: { status: 'CONFIRMED', import_type: 'INSPECTION_SCHEDULE',
      created_at: '2026-12-01', parse_summary: { rows: '旧格式提醒原文', field_mappings: [null] } } })
    const old = mountSource({})
    await flushPromises()
    expect(old.text()).toContain('旧格式提醒原文')
    old.unmount()
    read.mockResolvedValueOnce({ data: { status: 'CONFIRMED', import_type: 'INSPECTION_SCHEDULE',
      created_at: '2026-12-02', parse_summary: { rows: [{ ...rows[0], contract_no: 1789 }], field_mappings: [null] } } })
    const numeric = mountSource({ candidateSearch: '1789' })
    await flushPromises()
    expect(numeric.text()).toContain('1 条本批候选')
    numeric.unmount()
  })

  it('reads exact linked marks on demand and opens the original files in read-only mode', async () => {
    const marks = vi.spyOn(cartonScheduleMarksApi, 'get').mockResolvedValue({
      factory_id: 'huaxing', batch_id: 'old', assets: [],
      rows: [{ source_sheet: '原表', source_row: 12, source_fingerprint: 'source-fingerprint', status: 'UPLOADED', asset_ids: ['asset'] }],
    })
    read.mockResolvedValueOnce({ data: {
      status: 'CONFIRMED', import_type: 'WEEKLY_SCHEDULE', created_at: '2026-12-08', parse_summary: { rows },
    } }).mockResolvedValueOnce({ data: { status: 'NO_CURRENT' } })
    const view = mountSource({ sheet: '原表', row: 12, canReadMarks: false })
    try {
      await flushPromises()
      expect(view.text()).not.toContain('查看关联箱唛')
      expect(marks).not.toHaveBeenCalled()
      await view.setProps({ canReadMarks: true })
      await view.findAll('button').find(button => button.text() === '查看关联箱唛')!.trigger('click')
      await flushPromises()
      expect(marks).toHaveBeenCalledWith('huaxing', 'old', expect.any(AbortSignal), [{ source_sheet: '原表', source_row: 12 }])
      expect(view.getComponent(CartonQuickAssetLibrary).props()).toMatchObject({
        readOnly: true, documentContext: { source: 'SCHEDULE', kind: 'SCHEDULE', id: 'old', sheet: '原表', row: 12, fingerprint: 'source-fingerprint' },
      })
    } finally { marks.mockRestore(); view.unmount() }
  })
})
