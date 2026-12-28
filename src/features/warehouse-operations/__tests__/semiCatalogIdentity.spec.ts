import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import type { SemiMasterRecord } from '@/api/semiMaster'
import { semiIdentityKey, semiMaterialIssue } from '../semiPresentation'
import SemiMasterEditor from '../SemiMasterEditor.vue'

const product: SemiMasterRecord = {
  id: 'p',
  kind: 'PRODUCT',
  code: 'PT-01',
  name: '耳仔',
  part: '左耳',
  style_no: 'A01',
  status: 'ACTIVE',
  revision: 1,
}

describe('半成品仓档案身份', () => {
  it('按纸单查重，保留编码中的前导零及连字符', () => {
    expect(semiIdentityKey(' Ｐｔ－ ０１ ')).toBe(semiIdentityKey('PT-01'))
    expect(semiIdentityKey('PT-1')).not.toBe(semiIdentityKey('PT-01'))
    expect(semiIdentityKey('PT01')).not.toBe(semiIdentityKey('PT-01'))
  })

  it('能凭原单续收停用单位，新单不能换一种写法或旧称继续用', () => {
    const records: SemiMasterRecord[] = [
      { ...product, status: 'INACTIVE' },
      { id: 's', code: 'GX', name: '裁片回仓', kind: 'PROCESS_STATE', status: 'INACTIVE', revision: 1 },
      {
        id: 'u',
        code: 'PR',
        name: '雙',
        ledger_name: '双',
        aliases: ['pair'],
        kind: 'UNIT',
        status: 'INACTIVE',
        revision: 3,
      },
    ]
    expect(semiMaterialIssue(records, { item_code: 'ＰＴ－０１' })).toContain('产品已停用')
    expect(semiMaterialIssue(records, { process_state: '裁 片回仓' })).toContain('加工状态已停用')
    expect(semiMaterialIssue(records, { unit: 'PA IR' })).toContain('计量单位已停用')
    expect(semiMaterialIssue(records, { unit: '双' }, '双')).toBe('')
    expect(semiMaterialIssue(records, { unit: '双' }, '箱')).toContain('已停用')
    expect(semiMaterialIssue(records, { item_code: 'PT-1' })).toBe('')
    expect(semiMaterialIssue([product], { item_code: 'ＰＴ－０１', part: '右耳' })).toContain('左耳')
    expect(semiMaterialIssue([product], { item_code: 'PT-01', part: '左耳' })).toBe('')
  })

  it('已有资料无修改不能空记一笔，未使用的工序可以修正名称，改回原名后无需保存', async () => {
    const state: SemiMasterRecord = {
      id: 's',
      code: 'GX',
      name: '裁片汇仓',
      kind: 'PROCESS_STATE',
      status: 'ACTIVE',
      revision: 1,
    }
    const w = mount(SemiMasterEditor, {
      props: { kind: state.kind, record: state, records: [state] },
      global: {
        stubs: {
          WarehouseDetailDialog: { template: '<section><slot/><slot name="actions"/></section>' },
        },
      },
    })
    const name = w.findAll('input')[1]!
    expect(name.attributes('readonly')).toBeUndefined()
    const save = w.get('button[type=submit]')
    expect(save.attributes('disabled')).toBeDefined()
    await name.setValue('裁片回仓')
    expect(save.attributes('disabled')).toBeUndefined()
    await name.setValue('裁片汇仓')
    expect(save.attributes('disabled')).toBeDefined()
    w.unmount()
  })

  it('新增产品在点保存前提示重复编码、同款同部位和同规格，右耳可另建', async () => {
    const w = mount(SemiMasterEditor, {
      props: { kind: 'PRODUCT', records: [product] },
      global: {
        stubs: {
          WarehouseDetailDialog: { template: '<section><slot/><slot name="actions"/></section>' },
        },
      },
    })
    const [code, name, style, part] = w.findAll('input')
    await code!.setValue('ＰＴ－ ０１')
    await name!.setValue('耳仔')
    expect(w.get('[role="alert"]').text()).toContain('编码已存在')
    expect(w.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await code!.setValue('PT-02')
    await style!.setValue('Ａ０１')
    await part!.setValue('左 耳')
    expect(w.get('[role="alert"]').text()).toContain('同款同部位同规格')
    await part!.setValue('右耳')
    expect(w.find('[role="alert"]').exists()).toBe(false)
    expect(w.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
    w.unmount()
  })
})
