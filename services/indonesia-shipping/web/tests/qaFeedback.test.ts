// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import IndoDirectoryTable from '../src/components/ui/IndoDirectoryTable.vue'
import { OrderGrid } from '../src/features/orders/OrderGrid'
import { orderGateway } from './fixtures/orderGateway'

it.each(['00:05', '23:55'])('dates the synthetic purchase order on the local business day at %s', (time) => {
  vi.useFakeTimers()
  try {
    vi.setSystemTime(new Date('2026-12-03T' + time + ':00'))
    const url = new URL('http://fixture.invalid/purchase')
    const { data } = orderGateway(true).request('GET', url, undefined)
    expect(data).toMatchObject([{ order_date: '2026-12-03' }])
  } finally {
    vi.useRealTimers()
  }
})

it('keeps each page-size chooser labelled and scoped to its own table', async () => {
  const rows = Array.from({ length: 54 }, (_, i) => ({ id: i + 1 }))
  const view = mount(
    defineComponent({
      setup: () => () =>
        h('main', [
          h(
            IndoDirectoryTable<{ id: number }>,
            { label: '报价', rows, pageSize: 10, rowKey: (r) => r.id },
            { default: ({ row }: { row: { id: number } }) => h('tr', [h('td', row.id)]) },
          ),
          h(OrderGrid, {
            columns: [{ title: '物料', dataIndex: 'id' }],
            dataSource: rows,
            pagination: { defaultPageSize: 10, showSizeChanger: true },
          }),
        ]),
    }),
    { attachTo: document.body },
  )
  try {
    const tables = view.findAll('section.table-shell'),
      selectors = tables.map((w) => w.get<HTMLSelectElement>('footer select'))
    expect(selectors[0].element.id).not.toBe(selectors[1].element.id)
    for (const [i, select] of selectors.entries()) {
      expect(select.element.labels?.[0]?.textContent).toContain('每页')
      expect(select.element.name).toBe('page-size')
      expect(tables[i].get('.table-meta').text()).toContain('共 54 条')
      await tables[i].get('button[aria-label="下一页"]').trigger('click')
      expect(tables[i].get('.pager').text()).toContain('2 / 6')
      await select.setValue('50')
      expect(tables[i].get('.pager').text()).toContain('/ 2')
    }
  } finally {
    view.unmount()
  }
})
