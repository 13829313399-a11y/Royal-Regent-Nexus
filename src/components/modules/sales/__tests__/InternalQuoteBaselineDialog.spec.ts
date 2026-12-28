import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import InternalQuoteBaselineDialog from '@/components/modules/sales/internal-quote/InternalQuoteBaselineDialog.vue'

const freightRoutes = [
  { route_key: 'hk40', route_name: 'HK 40 柜', capacity_key: 'cap_40' as const, freight_hkd: '8000', lifting_hkd: '1200' },
  { route_key: 'hk20', route_name: 'HK 20 柜', capacity_key: 'cap_20' as const, freight_hkd: '7100', lifting_hkd: '900' },
]

function mountFreightDialog() {
  return mount(InternalQuoteBaselineDialog, {
    attachTo: document.body,
    props: {
      open: true, busy: false, canEdit: true,
      baseline: {
        factory_id: 'huaxing', workshop_code: 'huaxing-workshop', workshop_name: '华兴',
        revision: 5, source_type: 'custom',
        material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '8.50' }],
        machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
        freight_routes: freightRoutes.map((row) => ({ ...row })),
        updated_by: 'supervisor', updated_by_name: '业务主管', updated_at: '',
      },
    },
    global: { stubs: { Teleport: true } },
  })
}

describe('freight baseline validation', () => {
  it('requires at least one complete route after blank rows are removed', async () => {
    const wrapper = mountFreightDialog()
    try {
      await wrapper.get('[data-testid="delete-freight-hk40"]').trigger('click')
      await wrapper.get('[data-testid="delete-freight-hk20"]').trigger('click')
      await wrapper.get('[data-testid="add-freight-route"]').trigger('click')
      await wrapper.get('[data-testid="baseline-tab-materials"]').trigger('click')
      await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')
      expect(wrapper.emitted('save')).toBeUndefined()
      expect(wrapper.get('[role="alert"]').text()).toBe('运输方案至少保留一项')
      expect(wrapper.get('#quote-baseline-panel-freight').isVisible()).toBe(true)
    } finally { wrapper.unmount() }
  })

  it('allows correcting a highlighted route without losing its entered values', async () => {
    const wrapper = mountFreightDialog()
    try {
      await wrapper.get('[data-testid="lifting-cost-hk40"]').setValue('')
      await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')
      expect(wrapper.emitted('save')).toBeUndefined()
      await wrapper.get('[data-testid="lifting-cost-hk40"]').setValue('0')
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')
      expect(wrapper.emitted('save')?.[0]?.[0]).toMatchObject({
        freight_routes: [{ ...freightRoutes[0], lifting_hkd: '0' }, freightRoutes[1]],
      })
    } finally { wrapper.unmount() }
  })

  it('ignores fully blank generated rows while retaining edited routes and explicit zero costs', async () => {
    const wrapper = mountFreightDialog()
    try {
      await wrapper.get('[data-testid="add-freight-route"]').trigger('click')
      await wrapper.get('[data-testid="freight-name-2"]').setValue('   ')
      await wrapper.get('[data-testid="freight-cost-hk40"]').setValue('4620')
      await wrapper.get('[data-testid="lifting-cost-hk20"]').setValue('0')
      await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')
      expect(wrapper.emitted('save')?.[0]?.[0]).toMatchObject({
        revision: 5,
        freight_routes: [
          { ...freightRoutes[0], freight_hkd: '4620' },
          { ...freightRoutes[1], lifting_hkd: '0' },
        ],
      })
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.findAll('.freight-baseline-table tbody tr')).toHaveLength(2)
    } finally { wrapper.unmount() }
  })

  it.each([
    ['', 'cap_40', '100', '0', '运输方案名称', 0],
    ['新增方案', '', '100', '0', '容量类型', 1],
    ['新增方案', 'cap_40', '', '0', '运费 HKD', 2],
    ['新增方案', 'cap_40', '100', '', '吊柜费 HKD', 3],
    ['新增方案', 'cap_40', '-1', '0', '运费 HKD', 2],
    ['', '', '0', '', '运输方案名称', 0],
  ])('retains partial/invalid route (%s, %s, %s, %s) and focuses its error', async (name, capacity, freight, lifting, label, field) => {
    const wrapper = mountFreightDialog()
    try {
      // A blank row before the started row must not shift error targeting.
      await wrapper.get('[data-testid="add-freight-route"]').trigger('click')
      await wrapper.get('[data-testid="add-freight-route"]').trigger('click')
      const inputs = wrapper.findAll('.freight-baseline-table tbody tr')[3].findAll('input')
      for (const [index, value] of [name, capacity, freight, lifting].entries()) {
        await inputs[index].setValue(value)
      }
      await wrapper.get('[data-testid="baseline-tab-materials"]').trigger('click')
      await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')
      expect(wrapper.emitted('save')).toBeUndefined()
      expect(wrapper.get('[role="alert"]').text()).toContain('第 3 项运输方案')
      expect(wrapper.get('[role="alert"]').text()).toContain(label)
      expect(wrapper.get('#quote-baseline-panel-freight').isVisible()).toBe(true)
      const invalidInput = wrapper.findAll('.freight-baseline-table tbody tr')[2].findAll('input')[Number(field)]
      expect(invalidInput.attributes('aria-invalid')).toBe('true')
      expect(document.activeElement).toBe(invalidInput.element)
    } finally { wrapper.unmount() }
  })
})

describe('InternalQuoteBaselineDialog', () => {
  it('shows one large pricing region at a time through four clickable tabs', async () => {
    const wrapper = mount(InternalQuoteBaselineDialog, {
      props: {
        open: true,
        busy: false,
        canEdit: true,
        baseline: {
          factory_id: 'huaxing',
          workshop_code: 'huaxing-workshop',
          workshop_name: '华兴',
          revision: 1,
          source_type: 'custom',
          material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '8.50' }],
          machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
          freight_routes: freightRoutes.map((row) => ({ ...row })),
          updated_by: 'system',
          updated_by_name: '系统导入',
          updated_at: '2026-07-18 11:24:14',
        },
      },
      global: { stubs: { Teleport: true } },
    })

    expect(wrapper.get('#quote-baseline-panel-materials').isVisible()).toBe(true)
    expect(wrapper.get('#quote-baseline-panel-machines').isVisible()).toBe(false)
    expect(wrapper.get('#quote-baseline-panel-freight').isVisible()).toBe(false)

    await wrapper.get('[data-testid="baseline-tab-machines"]').trigger('click')
    expect(wrapper.get('[data-testid="baseline-tab-materials"]').attributes('aria-selected')).toBe('false')
    expect(wrapper.get('[data-testid="baseline-tab-machines"]').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#quote-baseline-panel-materials').attributes('style')).toContain('display: none')
    expect(wrapper.get('#quote-baseline-panel-machines').attributes('style')).toBe('')

    await wrapper.get('[data-testid="baseline-tab-freight"]').trigger('click')
    expect(wrapper.get('[data-testid="baseline-tab-machines"]').attributes('aria-selected')).toBe('false')
    expect(wrapper.get('[data-testid="baseline-tab-freight"]').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#quote-baseline-panel-machines').attributes('style')).toContain('display: none')
    expect(wrapper.get('#quote-baseline-panel-freight').attributes('style')).toBe('')

    await wrapper.get('[data-testid="baseline-tab-paper"]').trigger('click')
    expect(wrapper.get('#quote-baseline-panel-freight').isVisible()).toBe(false)
    expect(wrapper.get('#quote-baseline-panel-paper').isVisible()).toBe(true)
  })

  it('edits paper prices from the shared card header and keeps actions out of read-only mode', async () => {
    const wrapper = mountFreightDialog()
    try {
      await wrapper.get('[data-testid="baseline-tab-paper"]').trigger('click')
      const paper = () => wrapper.get('#quote-baseline-panel-paper')
      const add = paper().get('.quote-baseline-card-title button')
      expect(add.text()).toBe('新增纸材')
      expect(paper().get('tbody td').attributes('colspan')).toBe('4')
      await add.trigger('click')
      await paper().get('[aria-label="纸材名称"]').setValue('A=B')
      await paper().get('[aria-label="纸材系数 HKD"]').setValue('2.6000')
      await paper().get('[aria-label="纸材来源说明"]').setValue('示例')
      await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')
      expect(wrapper.emitted('save')?.[0]?.[0]).toMatchObject({
        paper_prices: [{ name: 'A=B', price_factor_hkd: '2.6000', remark: '示例' }],
      })
      await wrapper.setProps({ busy: true })
      expect(paper().get('.quote-baseline-card-title button').attributes('disabled')).toBeDefined()
      expect(paper().get('[aria-label="删除纸材"]').attributes('disabled')).toBeDefined()
      await wrapper.setProps({ busy: false, canEdit: false })
      expect(paper().findAll('th')).toHaveLength(3)
      expect(paper().find('button').exists()).toBe(false)
      expect(paper().get('select').attributes('disabled')).toBeDefined()
      await wrapper.setProps({ canEdit: true })
      await paper().get('[aria-label="删除纸材"]').trigger('click')
      expect(paper().text()).toContain('尚未配置纸材目录')
    } finally {
      wrapper.unmount()
    }
  })

  it('normalizes edited number inputs before emitting the save payload', async () => {
    const wrapper = mount(InternalQuoteBaselineDialog, {
      props: {
        open: true,
        busy: false,
        canEdit: true,
        baseline: {
          factory_id: 'huaxing',
          workshop_code: 'huaxing-workshop',
          workshop_name: '华兴',
          revision: 1,
          source_type: 'custom',
          material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '8.50' }],
          machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
          freight_routes: freightRoutes.map((row) => ({ ...row })),
          updated_by: 'system',
          updated_by_name: '系统导入',
          updated_at: '2026-07-18 11:24:14',
        },
      },
      global: {
        stubs: { Teleport: true },
      },
    })

    expect(wrapper.get('[data-testid="material-price-0"]').attributes('step')).toBe('0.001')
    expect(wrapper.get('[data-testid="material-price-0"]').attributes('min')).toBe('0.001')
    await wrapper.get('[data-testid="baseline-tab-machines"]').trigger('click')
    expect(wrapper.get('[data-testid="machine-price-0"]').attributes('step')).toBe('0.001')
    expect(wrapper.get('[data-testid="machine-price-0"]').attributes('min')).toBe('0.001')
    await wrapper.get('[data-testid="baseline-tab-materials"]').trigger('click')

    await wrapper.get('[data-testid="material-price-0"]').setValue('9')
    await wrapper.get('[data-testid="machine-price-0"]').setValue('950')
    await wrapper.get('[data-testid="freight-name-0"]').setValue('香港 40 柜')
    await wrapper.get('[data-testid="freight-cost-hk40"]').setValue('8200')
    await wrapper.get('[data-testid="lifting-cost-hk40"]').setValue('1300')
    await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')

    expect(wrapper.emitted('save')).toEqual([[
      {
        revision: 1,
        paper_prices: [],
        workshop_name: '华兴',
        material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '9' }],
        machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '950' }],
        freight_routes: [
          { route_key: 'hk40', route_name: '香港 40 柜', capacity_key: 'cap_40', freight_hkd: '8200', lifting_hkd: '1300' },
          freightRoutes[1],
        ],
      },
    ]])
  })

  it('lets a business supervisor add and delete transport routes', async () => {
    const wrapper = mount(InternalQuoteBaselineDialog, {
      props: {
        open: true,
        busy: false,
        canEdit: true,
        baseline: {
          factory_id: 'huaxing',
          workshop_code: 'huaxing-workshop',
          workshop_name: '华兴',
          revision: 2,
          source_type: 'custom',
          material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '8.50' }],
          machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
          freight_routes: freightRoutes.map((row) => ({ ...row })),
          updated_by: 'supervisor',
          updated_by_name: '业务主管',
          updated_at: '2026-07-23 10:00:00',
        },
      },
      global: { stubs: { Teleport: true } },
    })

    expect(wrapper.get('[data-testid="freight-capacity-0"]').element.tagName).toBe('INPUT')
    expect(wrapper.get('[data-testid="freight-capacity-0"]').element).toHaveProperty('value', '40 尺柜容量')
    await wrapper.get('[data-testid="add-freight-route"]').trigger('click')
    await wrapper.get('[data-testid="freight-name-2"]').setValue('HK 8 吨车')
    await wrapper.get('[data-testid="freight-capacity-2"]').setValue('8 吨车容量')
    const newCost = wrapper.findAll('input[type="number"]').find((input) => input.attributes('aria-label') === 'HK 8 吨车运费 HKD')!
    await newCost.setValue('6500')
    const newLiftingCost = wrapper.findAll('input[type="number"]').find((input) => input.attributes('aria-label') === 'HK 8 吨车吊柜费 HKD')!
    await newLiftingCost.setValue('1100')
    await wrapper.get('[data-testid="delete-freight-hk20"]').trigger('click')
    await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')

    const payload = wrapper.emitted('save')?.[0]?.[0] as { freight_routes: typeof freightRoutes }
    expect(payload.freight_routes).toHaveLength(2)
    expect(payload.freight_routes[0]).toEqual(freightRoutes[0])
    expect(payload.freight_routes[1]).toMatchObject({
      route_name: 'HK 8 吨车',
      capacity_key: '8 吨车容量',
      freight_hkd: '6500',
      lifting_hkd: '1100',
    })
    expect(payload.freight_routes[1].route_key).toMatch(/^route_[a-z0-9_]+$/)
  })

  it('saves K and PC material rows while discarding an accidentally added blank row', async () => {
    const wrapper = mount(InternalQuoteBaselineDialog, {
      props: {
        open: true,
        busy: false,
        canEdit: true,
        baseline: {
          factory_id: 'huaxing',
          workshop_code: 'huaxing-workshop',
          workshop_name: '华兴',
          revision: 5,
          source_type: 'custom',
          material_prices: [{ material: 'TPR', grade: '透明橡胶料', price_hkd_lb: '17.00' }],
          machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
          freight_routes: freightRoutes.map((row) => ({ ...row })),
          updated_by: 'supervisor',
          updated_by_name: '业务主管',
          updated_at: '2026-07-22 18:48:21',
        },
      },
      global: {
        stubs: { Teleport: true },
      },
    })

    const addMaterialButton = wrapper.get('.quote-baseline-card-title button')
    await addMaterialButton.trigger('click')
    await addMaterialButton.trigger('click')
    await addMaterialButton.trigger('click')

    const materials = wrapper.findAll('input[aria-label="材质"]')
    const grades = wrapper.findAll('input[aria-label="料型"]')
    await materials[1].setValue('K料')
    await grades[1].setValue('KR-03NW')
    await wrapper.get('[data-testid="material-price-1"]').setValue('15.00')
    await materials[2].setValue('PC料')
    await grades[2].setValue('2605')
    await wrapper.get('[data-testid="material-price-2"]').setValue('12.50')
    await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')

    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.emitted('save')).toEqual([[
      {
        revision: 5,
        paper_prices: [],
        workshop_name: '华兴',
        material_prices: [
          { material: 'TPR', grade: '透明橡胶料', price_hkd_lb: '17.00' },
          { material: 'K料', grade: 'KR-03NW', price_hkd_lb: '15' },
          { material: 'PC料', grade: '2605', price_hkd_lb: '12.5' },
        ],
        machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
        freight_routes: freightRoutes,
      },
    ]])
    expect(wrapper.findAll('input[aria-label="材质"]')).toHaveLength(3)
  })

  it('still rejects a partially completed material row and identifies its position', async () => {
    const wrapper = mount(InternalQuoteBaselineDialog, {
      props: {
        open: true,
        busy: false,
        canEdit: true,
        baseline: {
          factory_id: 'huaxing',
          workshop_code: 'huaxing-workshop',
          workshop_name: '华兴',
          revision: 5,
          source_type: 'custom',
          material_prices: [{ material: 'ABS', grade: '750SW', price_hkd_lb: '8.50' }],
          machine_prices: [{ machine_range: '4A-6A', machine: '80T', shift_price_hkd: '940' }],
          freight_routes: freightRoutes.map((row) => ({ ...row })),
          updated_by: 'supervisor',
          updated_by_name: '业务主管',
          updated_at: '2026-07-22 18:48:21',
        },
      },
      global: {
        stubs: { Teleport: true },
      },
    })

    await wrapper.get('.quote-baseline-card-title button').trigger('click')
    await wrapper.findAll('input[aria-label="材质"]')[1].setValue('K料')
    await wrapper.get('[data-testid="save-pricing-baseline"]').trigger('click')

    expect(wrapper.emitted('save')).toBeUndefined()
    expect(wrapper.get('[role="alert"]').text()).toContain('第 2 项材料')
  })
})
