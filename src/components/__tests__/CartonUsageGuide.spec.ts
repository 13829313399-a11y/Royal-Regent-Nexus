import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import Guide from '../CartonUsageGuide.vue'
import { cartonGuideSections, cartonWarehouseGuideGroups } from '@/features/carton-procurement/usageGuide'
import { cartonSupplierGuideSections, cartonSupplierGuideGroups } from '@/features/carton-procurement/supplierUsageGuide'

function mountGuide(canReviewSupplierDeliveries = true, audience: 'warehouse' | 'supplier' = 'warehouse') {
  return mount(Guide, {
    props: { factoryName: '华兴', canReviewSupplierDeliveries, audience },
    global: { stubs: {
      DialogPortal: { template: '<slot />' }, DialogOverlay: true,
      DialogContent: { template: '<section role="dialog"><slot /></section>' },
    } },
  })
}

afterEach(() => vi.restoreAllMocks())

describe('carton usage guide interaction', () => {
  it('opens at everyday work and exposes all four warehouse groups without carrying them into the supplier guide', async () => {
    const wrapper = mountGuide()
    const groups = wrapper.get('[aria-label="仓库教程分组"]')
    expect(groups.findAll('button').map(button => button.text())).toEqual([...cartonWarehouseGuideGroups])
    expect(groups.get('button[aria-pressed="true"]').text()).toBe('每天日常工作')
    expect(wrapper.get('[aria-current="location"]').text()).toContain('每天先看工作看板')
    expect(wrapper.findAll('.carton-guide-chapter')).toHaveLength(13)
    expect(cartonGuideSections.map(section => section.number)).toEqual(Array.from({ length: 13 }, (_, index) => String(index + 1).padStart(2, '0')))
    expect(cartonWarehouseGuideGroups.map(group => cartonGuideSections.filter(section => section.group === group).length)).toEqual([6, 4, 1, 2])
    expect(wrapper.findAll('.carton-guide-chapter').at(-1)?.attributes('id')).toBe('carton-guide-opening')
    for (const [group, chapter] of [['常见特殊情况', '改单、追加'], ['月底月结专章', '月底对账与库存成本月结'], ['上线初始化', '基础资料与客户认领']]) {
      await groups.findAll('button').find(button => button.text() === group)!.trigger('click')
      expect(wrapper.get('[aria-current="location"]').text()).toContain(chapter)
      expect(groups.get('button[aria-pressed="true"]').text()).toBe(group)
    }
    const monthly = wrapper.get('#carton-guide-monthly')
    expect(monthly.get('table').text()).toContain('供应商')
    expect(monthly.text()).toContain('仅有仓库主管权限不能代表仓方签认或重开')
    expect(monthly.text()).toContain('纸箱部主管或经理')
    expect(wrapper.get('#carton-guide-monthly').text()).toContain('月底四步走')
    wrapper.unmount()
  })

  it('opens at supplier section 01 and switches between all three supplier groups', async () => {
    const wrapper = mountGuide(false, 'supplier')
    expect(wrapper.find('[aria-label="仓库教程分组"]').exists()).toBe(false)
    const groups = wrapper.get('[aria-label="供应商教程分组"]')
    expect(groups.findAll('button').map(button => button.text())).toEqual([...cartonSupplierGuideGroups])
    expect(groups.get('button[aria-pressed="true"]').text()).toBe('每天日常协同')
    expect(wrapper.get('[aria-current="location"]').text()).toContain('先看协同工作台')
    expect(wrapper.findAll('.carton-guide-chapter')).toHaveLength(9)
    expect(cartonSupplierGuideGroups.map(group => cartonSupplierGuideSections.filter(section => section.group === group).length)).toEqual([5, 2, 2])
    expect(cartonSupplierGuideSections.map(section => section.number)).toEqual(Array.from({ length: 9 }, (_, index) => '0' + (index + 1)))
    const changes = wrapper.get('#carton-guide-supplier-changes').text()
    expect(changes).toContain('补单已撤销 · 停止供应')
    expect(changes).toContain('确认收到停止通知')
    expect(changes).toContain('不能代替停供签收')
    expect(changes).toContain('显示已完成回执')
    const otherGroups = [
      ['常见变更与资料协同', '处理订单变更'],
      ['月底对账与查错反馈', '本月对账与退货签收'],
    ]
    for (const [group, chapter] of otherGroups) {
      await groups.findAll('button').find(button => button.text() === group)!.trigger('click')
      expect(wrapper.get('[aria-current="location"]').text()).toContain(chapter)
      expect(groups.get('button[aria-pressed="true"]').text()).toBe(group)
    }
    wrapper.unmount()
  })

  it('loads marked supplier images at their original size and leaves instructions available on an image failure', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {})
    const wrapper = mountGuide(false, 'supplier')
    const reader = wrapper.get('[aria-label="供应商教程正文"]')
    expect(reader.text()).not.toMatch(/本月对账只读|无需系统内确认|智能助手|无自动修复/)
    for (const section of cartonSupplierGuideSections) {
      expect(section.steps.length).toBeGreaterThanOrEqual(3)
      expect(section.steps.length).toBeLessThanOrEqual(4)
      expect(section.reminders.length).toBeLessThanOrEqual(3)
      const card = wrapper.get('#carton-guide-' + section.id)
      const images = card.findAll('img')
      expect(images.length).toBeGreaterThan(0)
      for (const image of images) {
        expect(image.attributes('src')).toMatch(/^\/carton-guide\/supplier\//)
        expect(image.attributes()).toMatchObject({ width: '1440', height: '900' })
      }
      expect(card.findAll('a[aria-label^="查看大图"]').map(link => link.attributes('href'))).toEqual(images.map(image => image.attributes('src')))
    }
    const start = wrapper.get('#carton-guide-supplier-start')
    await start.get('img').trigger('error')
    expect(start.get('[role="alert"]').text()).toContain('截图未能加载')
    expect(start.get('ol').text()).toContain('服务厂区')
    await wrapper.findAll('button').find(button => button.text() === '打印 / 保存 PDF')!.trigger('click')
    await flushPromises()
    expect(print).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('keeps every warehouse card short and opens the matching annotated screenshot at full size', () => {
    const wrapper = mountGuide()
    for (const section of cartonGuideSections) {
      expect(section.steps.length).toBeGreaterThanOrEqual(3)
      expect(section.steps.length).toBeLessThanOrEqual(4)
      expect(section.reminders.length).toBeLessThanOrEqual(3)
      const card = wrapper.get('#carton-guide-' + section.id)
      const images = card.findAll('img')
      expect(images.length).toBeGreaterThan(0)
      expect(card.findAll('a[aria-label^="查看大图"]').map(link => link.attributes('href'))).toEqual(images.map(image => image.attributes('src')))
    }
    const warehouse = wrapper.get('[aria-label="纸箱教程正文"]').text()
    expect(warehouse).not.toMatch(/业务通知|查看改单差异|确认收到并改单|车间接口显示待接入|智能助手|无自动修复|异常处理|本页只读|不在本页确认或锁账/)
    expect(wrapper.get('#carton-guide-purchase').text()).toContain('每箱净重、毛重按需选填')
    expect(wrapper.get('#carton-guide-schedule').text()).toContain('已有净重或毛重时自动展开')
    expect(wrapper.get('#carton-guide-schedule').text()).toContain('缺订单类型')
    expect(wrapper.get('#carton-guide-schedule').text()).toContain('仅本次使用')
    expect(wrapper.get('#carton-guide-schedule').text()).toContain('只存一套，每张订单都可追溯')
    expect(wrapper.get('#carton-guide-purchase').text()).toContain('订单备注选填，供应商可见')
    expect(wrapper.get('#carton-guide-purchase').text()).toContain('送货待收看已发未收的纸品')
    expect(wrapper.get('#carton-guide-receive').text()).toContain('前往收料历史处理')
    wrapper.unmount()
  })

  it('finds handoff, holds and withdrawal by operator terms and navigates to the schedule', async () => {
    const wrapper = mountGuide()
    const search = wrapper.get('input[aria-label="查找教程步骤"]')
    await search.setValue('排期待核对')
    expect(wrapper.get('#carton-guide-dashboard').text()).toContain('缺行不等于取消')
    for (const term of ['华康B', '已下单 / 历史', '生成河源统一表', '确认入账并同步纸箱仓', '预览撤销', '预演退回', '验货日']) {
      await search.setValue(term)
      expect(wrapper.get('#carton-guide-schedule').text()).toContain('主管也不能代撤')
    }
    await wrapper.get('#carton-guide-schedule button').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['weekly-check']])
    await wrapper.setProps({ audience: 'supplier' })
    await search.setValue('预览撤销')
    expect(wrapper.find('#carton-guide-schedule').exists()).toBe(false)
    wrapper.unmount()
  })

  it('finds batch import in the purchase reminder and keeps supplier chapter anchors unique', async () => {
    const wrapper = mountGuide()
    await wrapper.get('input[aria-label="查找教程步骤"]').setValue('批量建单')
    expect(wrapper.findAll('.carton-guide-chapter')).toHaveLength(1)
    expect(wrapper.get('#carton-guide-purchase').text()).toContain('导入 / 模板')
    await wrapper.get('input[aria-label="查找教程步骤"]').setValue('多选订单')
    expect(wrapper.get('#carton-guide-batch-append').text()).toContain('保留原单号、已收数量和历史记录')
    await wrapper.findAll('button').find(button => button.text() === '打开订单台账')!.trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['orders']])
    await wrapper.get('input[aria-label="查找教程步骤"]').setValue('')
    await wrapper.setProps({ audience: 'supplier' })
    const anchors = wrapper.findAll('.carton-guide-chapter').map(chapter => chapter.attributes('id'))
    expect(new Set(anchors).size).toBe(anchors.length)
    expect(wrapper.get('#carton-guide-supplier-feedback').text()).toContain('有效入库')
    expect(wrapper.get('#carton-guide-supplier-report').text()).toContain('问题反馈')
    wrapper.unmount()
  })

  it('offers supplier chapters and opens supplier workspaces without internal receiving navigation', async () => {
    const wrapper = mountGuide(false, 'supplier')
    expect(wrapper.text()).toContain('供应商协同使用教程')
    expect(wrapper.find('#carton-guide-opening').exists()).toBe(false)
    await wrapper.get('input[aria-label="查找教程步骤"]').setValue('本月对账')
    expect(wrapper.get('#carton-guide-supplier-monthly').text()).toContain('纸箱部主管或经理')
    expect(wrapper.get('#carton-guide-supplier-monthly').text()).toContain('有重开权限的纸箱部主管或经理')
    expect(wrapper.find('#carton-guide-supplier-dispatch').exists()).toBe(false)
    await wrapper.findAll('button').find(button => button.text() === '打开月结对账')!.trigger('click')
    expect(wrapper.emitted('supplierNavigate')).toEqual([['supplier-settlements']])
    expect(wrapper.emitted('navigate')).toBeUndefined()
    wrapper.unmount()
  })

  it('prints all supplier chapters after filtering, without warehouse instructions', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {})
    const wrapper = mountGuide(false, 'supplier')
    await wrapper.get('input[aria-label="查找教程步骤"]').setValue('本月对账')
    await wrapper.findAll('button').find(button => button.text() === '打印 / 保存 PDF')!.trigger('click')
    await flushPromises()
    expect(wrapper.find('#carton-guide-supplier-start').exists()).toBe(true)
    expect(wrapper.find('#carton-guide-supplier-report').exists()).toBe(true)
    expect(wrapper.findAll('.carton-guide-chapter')).toHaveLength(9)
    expect(wrapper.get<HTMLInputElement>('input[aria-label="查找教程步骤"]').element.value).toBe('')
    expect(wrapper.find('#carton-guide-master').exists()).toBe(false)
    expect(print).toHaveBeenCalledOnce()
    wrapper.unmount()
  })

  it('searches instructions and requests only the corresponding workspace', async () => {
    const wrapper = mountGuide()
    const search = wrapper.get<HTMLInputElement>('input[aria-label="查找教程步骤"]')
    await search.setValue('历史旧单衔接')
    expect(wrapper.find('#carton-guide-opening').exists()).toBe(true)
    expect(wrapper.find('#carton-guide-master').exists()).toBe(false)
    await wrapper.get('#carton-guide-opening').findAll('button').find(button => button.text() === '回到教程开头')!.trigger('click')
    expect(search.element.value).toBe('')
    expect(wrapper.get('[aria-current="location"]').text()).toContain('每天先看工作看板')
    await search.setValue('历史旧单衔接')
    await wrapper.findAll('button').find(button => button.text() === '打开期初库存')!.trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['opening-inventory']])
    wrapper.unmount()
  })

  it('prints the complete guide even after a reader filters chapters', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {})
    const wrapper = mountGuide()
    await wrapper.get('input[aria-label="查找教程步骤"]').setValue('历史旧单衔接')
    await wrapper.findAll('button').find(button => button.text() === '打印 / 保存 PDF')!.trigger('click')
    await flushPromises()
    expect(wrapper.get<HTMLInputElement>('input[aria-label="查找教程步骤"]').element.value).toBe('')
    expect(wrapper.find('#carton-guide-master').exists()).toBe(true)
    expect(wrapper.find('#carton-guide-monthly').exists()).toBe(true)
    expect(print).toHaveBeenCalledOnce()
    wrapper.unmount()
  })

  it('explains failed images before printing and respects the receiving entry permission', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {})
    const wrapper = mountGuide(false)
    expect(wrapper.findAll('button').some(button => button.text() === '打开本厂供应商待收')).toBe(false)
    await wrapper.get('#carton-guide-opening img').trigger('error')
    await wrapper.findAll('button').find(button => button.text() === '打印 / 保存 PDF')!.trigger('click')
    await flushPromises()
    expect(wrapper.findAll('[role="alert"]').map(row => row.text()).join(' ')).toContain('示意图未能完整加载')
    expect(print).not.toHaveBeenCalled()
    wrapper.unmount()
  })
})
