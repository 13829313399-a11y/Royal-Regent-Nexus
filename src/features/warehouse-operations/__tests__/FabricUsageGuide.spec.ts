import { afterEach, describe, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import FabricUsageGuide from '../FabricUsageGuide.vue'
import { fabricGuideChapters, fabricGuideGroups, fabricGuideWorkflow } from '../fabricUsageGuide'

function openGuide() {
  const wrapper = mount(FabricUsageGuide, {
    attachTo: document.body,
    global: { stubs: {
      DialogPortal: { template: '<slot />' },
      DialogOverlay: true,
      DialogContent: { template: '<section role="dialog"><slot /></section>' },
    } },
  })
  cleanup.push(() => wrapper.unmount())
  return { wrapper, dialog: new DOMWrapper(document.body).get('.fabric-guide-dialog') }
}

const cleanup: (() => void)[] = []
afterEach(() => {
  cleanup.splice(0).reverse().forEach(unmount => unmount())
  vi.restoreAllMocks()
})

describe('fabric warehouse usage guide', () => {
  it('lists four groups and all twelve chapters with short steps and checked picture paths', async () => {
    const { dialog } = openGuide()
    const groups = dialog.findAll('.fabric-guide-groups button')
    expect(groups.map(group => group.text())).toEqual([...fabricGuideGroups])
    const chapterLinks = () => dialog.findAll('.fabric-guide-chapter-link')
    for (const [index, count] of [6, 3, 1, 2].entries()) {
      await groups[index]!.trigger('click')
      expect(groups[index]!.attributes('aria-pressed')).toBe('true')
      expect(chapterLinks()).toHaveLength(count)
      expect(chapterLinks()[0]!.attributes('aria-current')).toBe('location')
    }
    const rendered = dialog.findAll('article')
    expect(rendered.map(chapter => chapter.get('.fabric-guide-chapter-number').text())).toEqual(
      Array.from({ length: 12 }, (_, index) => String(index + 1).padStart(2, '0')),
    )
    expect(dialog.get('.fabric-guide-overview img').attributes('src')).toBe(fabricGuideWorkflow.src)
    for (const [index, chapter] of rendered.entries()) {
      const steps = chapter.findAll('.fabric-guide-steps li')
      expect(steps.length).toBeGreaterThanOrEqual(3)
      expect(steps.length).toBeLessThanOrEqual(4)
      expect(chapter.findAll('.fabric-guide-reminders li').length).toBeLessThanOrEqual(3)
      const pictures = chapter.findAll('figure')
      expect(pictures.length).toBeGreaterThanOrEqual(1)
      expect(pictures.length).toBeLessThanOrEqual(4)
      expect(pictures.map(picture => picture.get('img').attributes('src'))).toEqual(
        fabricGuideChapters[index]!.photos.map(photo => photo.src),
      )
      for (const picture of pictures) {
        expect(picture.get('img').attributes('src')).toMatch(/^\/fabric-guide\/warehouse\/guide\d{2}[a-z]?\.svg$/)
        expect(picture.get('a').attributes()).toMatchObject({ href: picture.get('img').attributes('src'), target: '_blank', rel: 'noopener' })
      }
    }
    expect(dialog.text()).toContain('质检由 QC 负责')
    expect(dialog.text()).toContain('空白归「未注明客户」')
    expect(dialog.text()).toContain('导出交账套件')
    expect(dialog.text()).toContain('锁月，解锁必填原因')
    expect(dialog.text()).toContain('四类活账切账与防漏核对')
    expect(dialog.text()).toContain('批准人与批准依据')
    expect(dialog.text()).not.toMatch(/空白归「共用」|仓管登记质检|已经对接|电绣、丝印已开放/)
  })

  it('searches step text, clears a miss and emits the actual deep link', async () => {
    const { wrapper, dialog } = openGuide()
    const search = dialog.get('input[type=search]')
    await search.setValue('采购待核对 扫码')
    expect(dialog.get('[role=status]').text()).toMatch(/相关主题/)
    expect(dialog.find('#fabric-guide-dashboard').exists()).toBe(false)
    await dialog.get('#fabric-guide-handover .fabric-guide-destinations button:last-child').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([[{
      label: '打开扫码入库', path: '/modules/pmc-warehouse/material-handover',
      query: { factory: 'huakang-c', tab: 'scan' },
    }]])
    await search.setValue('xyz404')
    expect(dialog.text()).toContain('没有找到相关主题')
    await dialog.get('[aria-label="清空搜索"]').trigger('click')
    expect(dialog.findAll('article')).toHaveLength(12)
    expect(dialog.findAll('#fabric-guide-checklist input[type=checkbox]')).toHaveLength(5)
    expect(document.activeElement).toBe(search.element)
  })

  it('retains readable steps after an image error and blocks print', async () => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {})
    const { dialog } = openGuide()
    await dialog.get('.fabric-guide-photo img').trigger('error')
    expect(dialog.get('.fabric-guide-photo').text()).toContain('文字步骤仍可阅读')
    expect(dialog.get('.fabric-guide-steps').text()).toContain('采购追货')
    await dialog.get('.fabric-guide-print-top').trigger('click')
    await flushPromises()
    expect(dialog.get('.fabric-guide-feedback').text()).toContain('有配图未能加载')
    expect(print).not.toHaveBeenCalled()
  })

  it.each([true, false])('decodes the full guide from filtered results before allowing print (%s)', async decodes => {
    const print = vi.spyOn(window, 'print').mockImplementation(() => {})
    const previous = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'decode')
    cleanup.push(() => {
      if (previous) Object.defineProperty(HTMLImageElement.prototype, 'decode', previous)
      else Reflect.deleteProperty(HTMLImageElement.prototype, 'decode')
    })
    const decode = vi.fn(async () => { if (!decodes) throw new Error('test decoding failure') })
    Object.defineProperty(HTMLImageElement.prototype, 'decode', { configurable: true, value: decode })
    const { dialog } = openGuide()
    await dialog.get('input[type=search]').setValue('扫码')
    await dialog.get('.fabric-guide-print-bottom').trigger('click')
    await flushPromises()
    expect(decode).toHaveBeenCalledTimes(1 + fabricGuideChapters.reduce((count, chapter) => count + chapter.photos.length, 0))
    expect(dialog.findAll('article')).toHaveLength(12)
    expect(print).toHaveBeenCalledTimes(decodes ? 1 : 0)
  })
})
