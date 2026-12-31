// @vitest-environment jsdom
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import EpReportEditor from '../ep/EpReportEditor.vue'
import { emptyReport } from '../ep/report'

function openEditor(readonly = false) {
  return mount(EpReportEditor, {
    attachTo: document.body,
    props: { initial: emptyReport(), existing: false, readonly },
  })
}
function namedField(label: string) {
  return new DOMWrapper(
    document.querySelector<HTMLInputElement | HTMLTextAreaElement>(`[aria-label="${label}"]`)!,
  )
}
async function go(address: string) {
  const field = namedField('单元格地址')
  await field.setValue(address)
  await field.trigger('keydown.enter')
}
async function tab(name: string) {
  const button = [...document.querySelectorAll('.ep-tabs button')].find(
    (b) => b.textContent === name,
  )!
  await new DOMWrapper(button).trigger('click')
}
afterEach(() => {
  document.body.innerHTML = ''
})

describe('EP spreadsheet controls', () => {
  it('links a merged address and formula bar to the same field, and restores each sheet selection and zoom', async () => {
    const editor = openEditor()
    try {
      await flushPromises()
      expect(namedField('缩放百分比').element.value).toBe('100')
      await go('E6')
      expect(namedField('公式栏').element.tagName).toBe('INPUT')
      await namedField('公式栏').setValue('0012')
      expect(namedField('货号').element.value).toBe('0012')
      await tab('附页')
      expect(namedField('缩放百分比').element.value).toBe('100')
      await go('d37')
      expect(namedField('单元格地址').element.value).toBe('C37')
      const method = namedField('测试方法 37')
      expect(document.activeElement).toBe(method.element)
      await namedField('公式栏').setValue('本次测试方法\n第二步')
      expect(method.element.value).toBe('本次测试方法\n第二步')
      await method.setValue('修订后的方法')
      expect(namedField('公式栏').element.value).toBe('修订后的方法')
      const percentage = namedField('缩放百分比')
      percentage.element.value = '85'
      await percentage.trigger('input')
      await percentage.trigger('keydown.enter')
      await tab('受力图')
      expect(namedField('缩放百分比').element.value).toBe('100')
      expect(namedField('公式栏').attributes('readonly')).toBeDefined()
      await go('A33')
      await namedField('公式栏').setValue('自填受力要求')
      expect(namedField('安全性拉力').element.value).toBe('自填受力要求')
      await tab('附页')
      expect(namedField('缩放百分比').element.value).toBe('85')
      expect(namedField('单元格地址').element.value).toBe('C37')
      expect(namedField('公式栏').element.value).toBe('修订后的方法')
    } finally {
      editor.unmount()
    }
  }, 15000)

  it('keeps the formula bar read-only for locked reports while allowing navigation', async () => {
    const editor = openEditor(true)
    try {
      await flushPromises()
      await tab('附页')
      await go('C37')
      expect(namedField('公式栏').attributes('readonly')).toBeDefined()
      await namedField('公式栏').setValue('无权修改')
      await go('C38')
      await go('C37')
      expect(namedField('公式栏').element.value).toBe('')
    } finally {
      editor.unmount()
    }
  })
})
