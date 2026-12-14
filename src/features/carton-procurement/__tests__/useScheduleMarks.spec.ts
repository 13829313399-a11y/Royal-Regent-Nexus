import { defineComponent, reactive } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useScheduleMarks } from '../useScheduleMarks'
import type { ScheduleMarksWorkspace } from '@/api/cartonScheduleMarks'

const api = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('@/api/cartonScheduleMarks', () => ({ cartonScheduleMarksApi: api }))
const response = (factory_id = 'huaxing', batch_id = 'B1'): ScheduleMarksWorkspace => ({ factory_id, batch_id,
  rows: [{ source_sheet: 'ITEM', source_row: 4, status: 'UPLOADED', asset_ids: ['FILE'] }],
  assets: [{ id: 'FILE', file_name: '原箱唛.pdf', usage_status: 'READY' }] })
const page = (scope: { factory: string; batch: string; viewer: string; enabled: boolean }) => ({
  ...scope, points: [{ batch_id: scope.batch, source_sheet: 'ITEM', source_row: 4 }],
})
beforeEach(() => vi.resetAllMocks())

describe('live schedule mark hints', () => {
  it('clears old data and ignores late success/errors across factory, batch and viewer changes', async () => {
    const scope = reactive({ factory: 'huaxing', batch: 'B1', viewer: 'A', enabled: true })
    let first!: (value: ScheduleMarksWorkspace) => void, second!: (reason: Error) => void
    api.get.mockImplementationOnce(() => new Promise(resolve => { first = resolve }))
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { second = reject }))
      .mockResolvedValue(response('huakang-a', 'B2'))
    let state!: ReturnType<typeof useScheduleMarks>
    const wrapper = mount(defineComponent({ setup() { state = useScheduleMarks(() => page(scope)); return () => null } }))
    scope.factory = 'huakang-a'; scope.batch = 'B2'; await flushPromises()
    scope.viewer = 'B'; await flushPromises()
    expect(api.get).toHaveBeenCalledTimes(3)
    first(response()); second(new Error('old failure')); await flushPromises()
    expect(state.hint('B2', 'ITEM', 4).row?.asset_ids).toEqual(['FILE'])
    expect(state.batches.has('B1')).toBe(false)
    expect(state.hint('B2').error).toBeUndefined()
    scope.enabled = false; await flushPromises()
    expect(state.batches.size).toBe(0); expect(state.hint('B2', 'ITEM', 4).loading).toBe(false)
    wrapper.unmount()
  })
  it('does not treat read failures as missing files and refreshes after focus', async () => {
    api.get.mockRejectedValueOnce(new Error('read failed')).mockResolvedValue(response())
    let state!: ReturnType<typeof useScheduleMarks>
    const wrapper = mount(defineComponent({ setup() { state = useScheduleMarks(() => page({ factory: 'huaxing', batch: 'B1', viewer: 'A', enabled: true })); return () => null } }))
    await flushPromises(); expect(state.hint('B1').error).toContain('read failed'); expect(state.hint('B1', 'ITEM', 4).row).toBeUndefined()
    window.dispatchEvent(new Event('focus')); await flushPromises()
    expect(state.hint('B1', 'ITEM', 4).row).toMatchObject({ status: 'UPLOADED' })
    wrapper.unmount()
  })
  it('rejects mismatched response scopes and never requests without read permission', async () => {
    const scope = reactive({ factory: 'huaxing', batch: 'B1', viewer: 'A', enabled: false })
    api.get.mockResolvedValue(response('huakang-a'))
    let state!: ReturnType<typeof useScheduleMarks>
    const wrapper = mount(defineComponent({ setup() { state = useScheduleMarks(() => page(scope)); return () => null } }))
    expect(api.get).not.toHaveBeenCalled()
    scope.enabled = true; await flushPromises()
    expect(state.hint('B1', 'ITEM', 4).row).toBeUndefined(); expect(state.hint('B1').error).toContain('范围')
    wrapper.unmount()
  })
})
