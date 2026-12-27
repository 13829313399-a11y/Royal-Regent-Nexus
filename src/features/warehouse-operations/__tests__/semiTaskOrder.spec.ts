import { describe, it, expect, vi } from 'vitest'
import { effectScope, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { RouterLinkStub } from '@vue/test-utils'
import type { WarehouseDocument, WarehouseOperationsWorkspace } from '@/api/warehouseOperations'
import SemiProcessingOrderSummary from '../SemiProcessingOrderSummary.vue'
import { compareSemiTasks, useSemiTaskOrder, type SemiTaskOrder } from '../semiTaskOrder'

vi.mock('@/stores/auth', () => ({ useAuthStore: () => ({ can: () => false }) }))
const task = (no: string, party: string, prod: string, due: string, day: string) =>
  ({
    id: no,
    sequence: 1,
    kind: 'TASK',
    business_date: day,
    data: {
      source_no: no,
      source_line: '1',
      counterparty: party,
      production_no: prod,
      due_date: due,
      quantity: '12',
      unit: '只',
      item_code: 'MT-02',
      task_origin: 'EXTERNAL',
    },
  }) as WarehouseDocument

describe('加工任务及点收', () => {
  it('用加工厂、生产单或实际日期排序，数字按自然顺序排，未填回期的放最后', () => {
    const rows = [
      task('a', 'B', 'SC-1', '2026-12-30', '2026-12-10'),
      task('b', 'A', 'SC-10', '', '2026-12-25'),
      task('c', 'A', 'SC-2', '2026-12-28', '2026-12-01'),
    ]
    const ordered = (order: SemiTaskOrder) =>
      rows
        .slice()
        .sort((a, b) => compareSemiTasks(order, a, b))
        .map((r) => r.id)
    expect(ordered('party')).toEqual(['c', 'b', 'a'])
    expect(ordered('production')).toEqual(['a', 'c', 'b'])
    expect(ordered('due')).toEqual(['c', 'a', 'b'])
    expect(ordered('created')).toEqual(['b', 'a', 'c'])
  })
  it('排列记忆仅保存当前账号的选项，换人不能带出', () => {
    const actor = ref('r6-keeper'),
      scope = effectScope()
    const setting = scope.run(() => useSemiTaskOrder(() => actor.value))!
    try {
      setting.value = 'due'
      actor.value = 'r6-reviewer'
      expect(setting.value).toBe('party')
      actor.value = 'r6-keeper'
      expect(setting.value).toBe('due')
    } finally {
      scope.stop()
      localStorage.removeItem('warehouse.huakang-c.semi.task-order.r6-keeper')
    }
  })
  it('计划 12，点收 9 后补回 1，调走 3 只仍待检，追溯最近的补回而不计原料、冲销和别单', () => {
    const t = {
      ...task('WW', 'A', 'SC1', '2026-12-25', '2026-12-10'),
      closed: true,
      received_quantity: '10',
      settled_output_difference: '2',
    }
    const receipt = (id: string, kind: string, sequence: number) => ({
      kind,
      id,
      sequence,
      business_date: '2026-12-26',
      data: { task_id: t.id, quantity: '1', source_no: id, unit: '只' },
    })
    const batch = (id: string, quantity: string, source_document = id) => ({
      id,
      quantity,
      source_document,
      unit: '只',
      quality_status: 'PENDING_INSPECTION',
    })
    const workspace = {
      documents: [
        t,
        receipt('DS', 'PROCESS_RETURN', 2),
        receipt('BH', 'PROCESS_LATE_RETURN', 3),
        { ...receipt('VOID', 'PROCESS_LATE_RETURN', 4), reversed: true },
      ],
      stock: [
        batch('DS', '6'),
        batch('transfer', '3', 'DS'),
        batch('BH', '1'),
        batch('VOID', '1'),
        batch('foreign', '90'),
        { ...batch('raw', '4'), unit: '片' },
      ],
    } as unknown as WarehouseOperationsWorkspace
    const panel = mount(SemiProcessingOrderSummary, {
      props: { workspace, task: t, hideOutputProgress: true },
      global: { stubs: { RouterLink: RouterLinkStub } },
    })
    try {
      expect(panel.text()).toContain('入库批待检 10 只')
      expect(
        panel
          .findAllComponents(RouterLinkStub)
          .find((link) => link.text() === '收发原凭证')
          ?.props('to'),
      ).toMatchObject({ query: { record: 'BH' } })
    } finally {
      panel.unmount()
    }
  })
})
