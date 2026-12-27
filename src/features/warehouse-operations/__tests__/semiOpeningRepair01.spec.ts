import { mount } from '@vue/test-utils'
import { describe, it, expect } from 'vitest'
import SemiReceiptPacks from '../SemiReceiptPacks.vue'
import { semiBusinessRoute } from '../semiWorkspaceHelpers'
import type { WarehouseDocument } from '@/api/warehouseOperations'

describe('F3 opening repair 01', () => {
  it('directly renders the first optional package row; supports extra packing and loose quantities', async () => {
    const w = mount(SemiReceiptPacks, { props: { modelValue: [], confirmed: false, actual: '105', unit: '双' } })
    expect(w.find('details').exists()).toBe(false)
    expect(w.find('section[aria-label="箱袋明细（选填）"]').exists()).toBe(true)
    expect(w.findAll('input').length).toBe(2)
    expect((w.findAll('input')[0]!.element as HTMLInputElement).value).toBe('1')
    expect((w.findAll('input')[1]!.element as HTMLInputElement).value).toBe('')
    expect(w.emitted('update:modelValue')).toBeUndefined()
    await w.findAll('input')[1]!.setValue('100')
    expect(w.emitted('update:modelValue')?.at(-1)?.[0]).toEqual([{ kind: 'BOX', count: '1', per_pack: '100' }])
    await w.setProps({ modelValue: [{ kind: 'BOX', count: '1', per_pack: '100' }] })
    expect(w.text()).toContain('包装合计 100 双')
    expect(w.text()).toContain('按实点总数入库')
    await w
      .findAll('button')
      .find((b) => b.text().includes('增加装法'))!
      .trigger('click')
    expect(w.emitted('update:modelValue')?.at(-1)?.[0]).toEqual([
      { kind: 'BOX', count: '1', per_pack: '100' },
      { kind: 'BOX', count: '1', per_pack: '' },
    ])
    await w.setProps({
      modelValue: [
        { kind: 'BOX', count: '1', per_pack: '100' },
        { kind: 'LOOSE', count: '1', per_pack: '5' },
      ],
    })
    expect(w.text()).toContain('包装合计 105 双')
    expect(w.find('input[type=checkbox]').exists()).toBe(false)
    w.unmount()
  })
  it('log navigation identifies the exact carry record and import group, not just opening page', () => {
    const log = (kind: string, meta: Record<string, string>) =>
      ({
        id: 'log',
        kind,
        data: { source_meta: { kind, reference: 'SOURCE-X', ...meta } },
      }) as unknown as WarehouseDocument
    for (const kind of ['F3_CARRY_DRAFT', 'F3_CARRY_DECISION', 'F3_OPEN_FEE']) {
      expect(semiBusinessRoute(log(kind, { opening_record_id: 'OC-X' }), new Map())?.query).toMatchObject({
        view: 'opening',
        carry: 'OC-X',
        record: '',
      })
    }
    expect(semiBusinessRoute(log('OPENING_IMPORT', { opening_batch_no: 'QC-X' }), new Map())?.query).toMatchObject({
      view: 'opening',
      opening_batch: 'QC-X',
      record: '',
    })
  })
})
