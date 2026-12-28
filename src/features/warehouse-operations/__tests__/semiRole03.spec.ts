import { describe, it, expect } from 'vitest'
import { reactive } from 'vue'
import { mount } from '@vue/test-utils'
import SemiTaskFields from '../SemiTaskFields.vue'
import type { WarehouseDocument, WarehouseDocumentInput } from '@/api/warehouseOperations'
describe('role workflow required basis', () => {
  it('shows the required warehouse approval reason outside the optional fold', () => {
    const draft = {
      kind: 'TASK',
      task_origin: 'EXTERNAL',
      release_id: 'r',
      planned_inputs: [],
      reason: '',
      business_date: '2026-12-23',
    } as unknown as WarehouseDocumentInput
    const w = mount(SemiTaskFields, {
      props: {
        modelValue: draft,
        releases: [],
        products: [],
        units: [],
        states: [],
        partners: [],
        canAdd: false,
        disabled: false,
        linked: true,
        requiresReason: true,
      },
    })
    const reason = w.get('[aria-label="业务依据"]')
    expect(reason.attributes()).toHaveProperty('required')
    expect(reason.element.closest('details')).toBeNull()
    expect(w.text()).toContain('提交主管审批')
    w.unmount()
  })
})
describe('原料与产出分离', () => {
  it('自动带出空白原料的产品、状态和单位，计划数仍按委外单填，不覆盖手工选择', async () => {
    const draft = reactive({
      kind: 'TASK',
      task_origin: 'EXTERNAL',
      release_id: '',
      item_code: 'OUT',
      quantity: '4',
      unit: '只',
      planned_inputs: [{ item_code: '', process_state: '', unit: '', quantity: '' }],
      business_date: '2026-12-23',
    }) as WarehouseDocumentInput
    const releases = ['A', 'B'].map(
      (id) =>
        ({
          id,
          data: {
            item_code: id,
            item_name: '原料' + id,
            process_state: '裁片',
            quantity: '80',
            unit: '片',
            production_no: 'P',
          },
        }) as WarehouseDocument,
    )
    const w = mount(SemiTaskFields, {
      props: {
        modelValue: draft,
        releases,
        products: [],
        units: [],
        states: [],
        partners: [],
        canAdd: false,
        disabled: false,
        linked: false,
      },
    })
    const pick = w.get('[aria-label="关联放产明细"]')
    await pick.setValue('A')
    expect(draft.planned_inputs).toEqual([{ item_code: 'A', process_state: '裁片', unit: '片', quantity: '' }])
    expect(draft).toMatchObject({ item_code: 'OUT', quantity: '4', unit: '只' })
    await pick.setValue('B')
    expect(draft.planned_inputs![0]!.item_code).toBe('B')
    const original = { item_code: 'C', process_state: '开料', unit: '码', quantity: '3' }
    Object.assign(draft.planned_inputs![0]!, original)
    await pick.setValue('A')
    expect(draft.planned_inputs![0]).toEqual(original)
    w.unmount()
  })
  it('shows actual input identity including units and distinct output fields', () => {
    const draft = {
      kind: 'TASK',
      task_origin: 'EXTERNAL',
      release_id: 'raw',
      planned_inputs: [],
      reason: '',
      business_date: '2026-12-23',
    } as unknown as WarehouseDocumentInput
    const row = {
      id: 'raw',
      data: {
        source_no: 'RAW-PAPER',
        source_line: '01',
        item_code: 'RAW',
        item_name: '甲料',
        process_state: '车缝完成',
        quantity: '80',
        unit: '片',
        production_no: 'P',
        part: '头',
        label_code: 'L',
      },
    }
    const w = mount(SemiTaskFields, {
      props: {
        modelValue: draft,
        releases: [row as any],
        products: [],
        units: [],
        states: [],
        partners: [],
        canAdd: false,
        disabled: false,
        linked: true,
      },
    })
    expect(w.text()).toContain('关联原料放产明细')
    expect(w.get('.chosen-release').text()).toContain('RAW-PAPER / 01 · RAW · 甲料 · 头 · 车缝完成 · 80 片')
    expect(w.text()).toContain('产出单位')
    expect(w.get('[aria-label="关联放产明细"]').attributes()).toHaveProperty('disabled')
    expect(w.get('[aria-label="关联放产明细"]').attributes()).not.toHaveProperty('required')
    expect(w.text()).toContain('按独立方案办理')
    w.unmount()
  })
})

describe('先选产品，再换手写纸单', () => {
  it('换产品时清掉上个档案自动带出的名称单位，不清人工填写内容，放产查找保留已选原料', async () => {
    const draft = reactive({
      kind: 'TASK',
      task_origin: 'EXTERNAL',
      release_id: '',
      item_code: '',
      item_name: '',
      unit: '',
      planned_inputs: [{ item_code: '', process_state: '', unit: '', quantity: '' }],
      business_date: '2026-12-23',
    }) as WarehouseDocumentInput
    const releases = Array.from(
      { length: 10 },
      (_, i) =>
        ({
          id: 'release' + i,
          data: {
            source_no: 'FC-91' + i,
            source_line: '02',
            item_code: 'MT-02',
            item_name: '同款小熊成品套',
            part: i === 8 ? '熊耳右' : '熊耳左',
            process_state: '开料',
            quantity: '10',
            unit: '只',
          },
        }) as WarehouseDocument,
    )
    const product = {
      kind: 'PRODUCT',
      code: 'MT-02',
      name: '同款小熊成品套',
      part: '整只',
      unit_code: 'U',
      status: 'ACTIVE',
    } as const
    const w = mount(SemiTaskFields, {
      props: {
        modelValue: draft,
        releases,
        products: [product as any],
        units: [{ code: 'U', name: '只', status: 'ACTIVE', kind: 'UNIT' } as any],
        states: [],
        partners: [],
        canAdd: true,
        disabled: false,
        linked: false,
        onProduct: () => {
          draft.item_name = product.name
          draft.unit = '只'
        },
      },
    })
    const select = (label: string) => w.get<HTMLSelectElement>('select[aria-label="' + label + '"]')
    async function paper(label: string) {
      const field = select(label)
      const option = Array.from(field.element.options).find((o) => o.text.includes('按纸单填写'))!
      await field.setValue(option.value)
    }
    await select('物料产品编码').setValue('MT-02')
    expect(w.find('[aria-label="名称规格"]').exists()).toBe(false)
    expect(draft.item_name).toBe(product.name)
    await paper('物料产品编码')
    expect(draft).toMatchObject({ item_code: '', item_name: '', unit: '' })
    await w.get('[aria-label="物料产品编码"]').setValue('PAPER')
    expect(w.find('[aria-label="名称规格"]').exists()).toBe(true)
    const search = w.get('[aria-label="查找关联放产明细"]')
    await search.setValue('熊耳右 918')
    expect(select('关联放产明细').element.options).toHaveLength(2)
    await select('关联放产明细').setValue('release8')
    expect(w.get('.chosen-release').text()).toContain('FC-918 / 02')
    const line = draft.planned_inputs![0]!
    expect(line).toMatchObject({ item_code: 'MT-02', process_state: '开料', unit: '只' })
    await search.setValue('不存在')
    expect(w.text()).toContain('已选原单不变')
    expect(select('关联放产明细').element.value).toBe('release8')
    Object.assign(line, { quantity: '7', unit: '片' })
    await paper('投入原料码1')
    expect(line).toMatchObject({ item_code: '', quantity: '7', unit: '片', process_state: '' })
    await w.get('.semi-paper-choice button').trigger('click')
    await select('物料产品编码').setValue('MT-02')
    Object.assign(draft, { item_name: '纸单更正品名', unit: '件' })
    await paper('物料产品编码')
    expect(draft).toMatchObject({ item_code: '', item_name: '纸单更正品名', unit: '件' })
  })
})
