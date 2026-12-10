import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import CartonScheduleFoldedMembers from '@/components/CartonScheduleFoldedMembers.vue'
import CartonScheduleWithdrawControl from '@/components/CartonScheduleWithdrawControl.vue'
import CartonScheduleWithdrawDialog from '@/components/CartonScheduleWithdrawDialog.vue'
import type { CartonImportBatchResponse } from '@/api/cartonProcurement'

const calls = vi.hoisted(() => ({ members: vi.fn(), preview: vi.fn(), undo: vi.fn() }))
vi.mock('@/features/carton-procurement/scheduleSummary', () => ({
  readFoldedScheduleMembers: calls.members, schedulePointKey: (row: { batch_id: string }) => row.batch_id,
}))
vi.mock('@/api/cartonProcurement', () => ({
  cartonProcurementApi: { previewScheduleWithdrawal: calls.preview, undoScheduleImport: calls.undo },
}))
const global = { stubs: { CartonOrderDetailDialog: { template: '<article><slot/><slot name="footer"/></article>' } } }
const status = { source_kind: 'UPLOADED' as const, blockers: [], row_count: 2, represented_sources: 2,
  effective_rows: 2, automatic_exceptions: 1, later_generated: false }
const upload = {
  id: 'new', factory_id: 'huaxing', import_type: 'WEEKLY_SCHEDULE', original_filename: 'old.xlsx',
  status: 'REQUIRES_REVIEW', schedule_withdraw: status, parse_summary: {},
} as CartonImportBatchResponse
const point = { batch_id: upload.id, source_sheet: 'ITEM', source_row: 5 }

describe('schedule closure components', () => {
  it('fetches old members on demand with the page version and emits the original coordinates', async () => {
    const old = { ...point, batch_id: 'old', filename: 'previous.xlsx', created_at: '2026-12-07' }
    calls.members.mockResolvedValueOnce([old])
    const view = mount(CartonScheduleFoldedMembers, { props: { factoryId: 'huaxing', representative: point, version: 'version', count: 1 }, global })
    expect(calls.members).not.toHaveBeenCalled()
    await view.get('button').trigger('click')
    await flushPromises()
    expect(calls.members).toHaveBeenCalledWith('huaxing', point, 'version', expect.any(AbortSignal))
    await view.findAll('button').at(-1)?.trigger('click')
    await flushPromises()
    expect(view.emitted('source')).toEqual([[old]])
    view.unmount()
  })

  it('omits the write entry for a viewer and shows blockers before opening a preview', () => {
    const restricted = mount(CartonScheduleWithdrawControl, { props: { batch: { ...upload, schedule_withdraw: null }, busy: false } })
    expect(restricted.find('button').exists()).toBe(false)
    const blocked = mount(CartonScheduleWithdrawControl, { props: { batch: {
      ...upload, schedule_withdraw: { ...status, blockers: ['历史箱唛绑定'] },
    }, busy: false } })
    expect(blocked.text()).toContain('历史箱唛绑定')
    expect(blocked.find('button').exists()).toBe(false)
  })

  it('requires red preview confirmation and a reason and retries with the same request id', async () => {
    calls.preview.mockResolvedValueOnce({ ...status, filename: 'old.xlsx', unique_count: 2, resurfaced_count: 1,
      replacement_count: 0, net_difference: -1, preview_fingerprint: 'current' })
    calls.undo.mockRejectedValueOnce(new Error('连接中断')).mockResolvedValueOnce({ ...upload, status: 'REJECTED' })
    const view = mount(CartonScheduleWithdrawDialog, { props: { factoryId: 'huaxing', batch: upload }, global })
    await flushPromises()
    expect(view.text()).toContain('本次退回会移除 2 条独有有效行')
    await view.get('textarea').setValue('核对原表后确认退回')
    expect(view.get<HTMLButtonElement>('button').element.disabled).toBe(true)
    await view.get('input[type=checkbox]').setValue(true)
    await view.get('form').trigger('submit')
    await flushPromises()
    expect(view.text()).toContain('连接中断')
    await view.get('form').trigger('submit')
    await flushPromises()
    expect(calls.undo.mock.calls.at(-1)).toEqual(calls.undo.mock.calls.at(-2))
    expect(view.emitted('complete')).toHaveLength(1)
    view.unmount()
  })
})
