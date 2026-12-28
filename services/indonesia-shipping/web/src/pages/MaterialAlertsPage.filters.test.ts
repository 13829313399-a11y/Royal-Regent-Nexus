// @vitest-environment jsdom
import { defineComponent, h, ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { api } from '../api/client'
import { TrackingList } from '../features/material-alerts/TrackingActions'
import { useMaterialAlertsWorkspace } from '../features/material-alerts/MaterialAlertsView'
import { clearTrackingColumn, trackingColumns } from '../features/material-alerts/TrackingColumns'
import TrackingHeaderFilter from '../components/TrackingHeaderFilter.vue'

afterEach(() => {
  vi.restoreAllMocks()
})

it('filters rows, restarts pagination, keeps version totals and clears all scopes', async () => {
  const items = Array.from({ length: 34 }, (_, i) => ({
    key: String(i),
    product_code: 'TRACK-' + i,
    order_nos: ['PO-' + i],
    order_count: 1,
    status: i === 33 ? 'covered' : 'normal',
    tracking_type: 'purchase',
    workflow_status: '已下单·待入库',
    required_qty: i,
    outbound_shortage_qty: 0,
    shortage_qty: 1,
  }))
  vi.spyOn(api, 'get').mockImplementation(
    async (url) => ({ data: url === '/material-alerts' ? { items } : [] }) as any,
  )
  let vm!: ReturnType<typeof useMaterialAlertsWorkspace>
  const wrapper = mount(
    defineComponent({
      setup() {
        vm = useMaterialAlertsWorkspace()
        return () => h(TrackingList, { workspace: vm.value })
      },
    }),
  )
  try {
    await flushPromises()
    expect(wrapper.findAllComponents(TrackingHeaderFilter)).toHaveLength(11)
    expect(vm.value.stats.shortage).toBe(34)
    expect(vm.value.filtered).toHaveLength(33)
    await wrapper.get('[aria-label="下一页"]').trigger('click')
    expect(wrapper.get('.pager').text()).toContain('2 / 2')
    const headers = wrapper.findAllComponents(TrackingHeaderFilter)
    headers[0].vm.$emit('change', { risks: ['normal'], columns: { ranges: { required_qty: { min: 1 } } } })
    await flushPromises()
    expect(vm.value.scope).toBe('全部')
    expect(vm.value.filtered).toHaveLength(32)
    expect(wrapper.get('.pager').text()).toContain('1 / 2')
    expect(wrapper.findAll('.has-filter')).toHaveLength(2)
    expect(vm.value.stats.covered).toBe(1)
    vm.value.setQ('missing')
    vm.value.setTypeScope('塑胶件')
    await flushPromises()
    expect(vm.value.filtered).toHaveLength(0)
    await wrapper
      .findAll('button')
      .find((b) => b.text() === '重置全部筛选')!
      .trigger('click')
    expect(wrapper.findAll('.has-filter')).toHaveLength(0)
    expect(vm.value.filtered).toHaveLength(34)
    expect(vm.value.stats.shortage).toBe(34)
  } finally {
    wrapper.unmount()
  }
}, 20000)

it('clearing one column leaves other dates, suppliers and numbers in effect', () => {
  const original = {
    suppliers: ['港正'],
    dueFrom: '2026-10-01',
    columns: { ranges: { required_qty: { min: 0 }, outbound_qty: { min: 3 }, available_qty: { max: 4 } } },
  }
  const cleared = clearTrackingColumn(original, trackingColumns.stock)
  expect(cleared).toEqual({
    suppliers: ['港正'],
    dueFrom: '2026-10-01',
    columns: { ranges: { required_qty: { min: 0 } } },
  })
  expect(original.columns.ranges.outbound_qty).toEqual({ min: 3 })
})

it('uses the actual header controls to filter zero quantities, show errors and reset one column', async () => {
  const filters = ref({
    suppliers: ['Supplier'],
  } as import('../utils/materialTrackingFilters').MaterialTrackingFilters)
  const wrapper = mount(
    defineComponent({
      setup() {
        return () =>
          h(TrackingHeaderFilter, {
            filters: filters.value,
            column: trackingColumns.stock,
            options: { risks: [], suppliers: [], steps: [], categories: [] },
            onChange: (value) => {
              filters.value = value
            },
          })
      },
    }),
    {
      global: {
        stubs: {
          PopoverRoot: { template: '<div><slot /></div>' },
          PopoverContent: { template: '<div><slot /></div>' },
          PopoverTrigger: { template: '<button><slot /></button>' },
          PopoverClose: { template: '<button><slot /></button>' },
          PopoverPortal: { template: '<div><slot /></div>' },
        },
      },
    },
  )
  try {
    await wrapper.get('[aria-label="实际库存最大值"]').setValue('0')
    expect(filters.value.columns?.ranges?.available_qty).toEqual({ max: 0 })
    await wrapper.get('[aria-label="实际库存最小值"]').setValue('5')
    expect(wrapper.get('[role=alert]').text()).toContain('最小值')
    expect(wrapper.find('.has-filter').exists()).toBe(true)
    await wrapper
      .findAll('button')
      .find((b) => b.text() === '重置本列')!
      .trigger('click')
    expect(wrapper.find('.has-filter').exists()).toBe(false)
    expect(filters.value.suppliers).toEqual(['Supplier'])
  } finally {
    wrapper.unmount()
  }
})
