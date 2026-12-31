// @vitest-environment jsdom
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import { h, nextTick, reactive } from 'vue'
import { expect, it, onTestFinished, vi } from 'vitest'
import ApplicationCover from '../applications/ApplicationCover.vue'
import ApplicationTestItems from '../applications/ApplicationTestItems.vue'
import { blankApplication, type ApplicationForm } from '../applications/application'
import { applicationOptions } from '../applications/applicationOptions'
import { addTransportRow } from '../applications/transportEdits'
import { photoBaseHeight, photoBox, photoFit, resizePhoto, stripRows } from '../applications/photoPlacement'
import * as photos from '../applications/transportPhotos'
import { readFileSync } from 'node:fs'
import { strFromU8, unzipSync } from 'fflate'
import { exportApplication } from '../ep/report'

vi.mock('../ep/report', async original => ({
  ...await original<typeof import('../ep/report')>(),
  loadEpAssets: async () => ({ template: {}, variants: {} }),
}))

const appendix = '[aria-label="运输报告附页"]'
const reportPane = '[aria-label="运输报告横向滚动区"]'
const cover = '[data-cell="B10"]'

function render(form: ApplicationForm, editable = false) {
  const wrapper = mount(ApplicationCover, {
    props: { form, editable, scope: editable ? { userId: 'qa', factoryId: 'huaxing' } : undefined },
    attachTo: document.body,
    slots: editable ? {
      default: () => h(ApplicationTestItems, { modelValue: form, scope: { userId: 'qa', factoryId: 'huaxing' } }),
    } : {},
  })
  onTestFinished(() => wrapper.unmount())
  const visible = (selector: string) => wrapper.find(selector).exists() && wrapper.find(selector).isVisible()
  async function click(label: string) {
    const button = wrapper.findAll('button').find(b => b.text() === label)
    expect(button, label).toBeDefined()
    await button!.trigger('click')
    await flushPromises()
  }
  const field = (ref: string) => wrapper.get<HTMLInputElement | HTMLTextAreaElement>(
    `${appendix} [data-cell="${ref}"] :is(input, textarea)`,
  )
  async function addAt(direction: '图片区向上' | '图片区向下' | '表尾向上' | '表尾向下') {
    await wrapper.get(`button[aria-label="${direction}添加单元格"]`).trigger('click')
    await flushPromises()
  }
  return { wrapper, visible, click, field, addAt }
}

it('colors one cell, a range and a whole column, restores automatic colors and previews without controls', async () => {
  const form = reactive(blankApplication('2026-12-31'))
  form.description = '做运输报告'
  form.items = [31]
  form.transport = { check: { R: '完整', splits: { R: ['侧面'] } } }
  const { wrapper, field, click } = render(form, true)
  const page = new DOMWrapper(document.body)
  const picker = () => page.get('[aria-label="选择字体颜色"]')
  async function open() {
    await wrapper.get('button[aria-label="字体颜色"]').trigger('click')
    await flushPromises()
  }
  async function choose(name: string) {
    await picker().findAll('button').find(b => b.attributes('aria-label') === name || b.text() === name)!.trigger('click')
    await flushPromises()
  }
  const quick = () => wrapper.get('button[aria-label^="应用字体颜色"]')
  expect(quick().attributes('disabled')).toBeDefined()
  await field('M17').trigger('focusin')
  await open()
  expect(picker().text()).toContain('M17')
  await choose('红色')
  expect(field('M17').element.style.color).toBe('rgb(255, 0, 0)')
  expect(field('M18').element.style.color).toBe('')
  await field('M18').trigger('mousedown', { button: 0, shiftKey: true })
  expect(wrapper.findAll('.entry.selected')).toHaveLength(2)
  await quick().trigger('click')
  expect(field('M18').element.style.color).toBe('rgb(255, 0, 0)')
  await open()
  await choose('选中整列')
  expect(wrapper.findAll('.entry.selected')).toHaveLength(4)
  await choose('蓝色')
  expect(field('M20').element.style.color).toBe('rgb(0, 0, 255)')
  expect(form.transport?.['test:31']).toEqual({ colors: { M: ['#0000FF'] } })
  await field('M17').trigger('focusin')
  await open()
  await choose('自动颜色')
  expect(field('M17').element.style.color).toBe('')
  expect(form.transport?.check?.colors).toBeUndefined()
  await field('M17').trigger('mousedown', { button: 0, buttons: 1 })
  await wrapper.get(appendix + ' [data-cell="N18"]').trigger('mouseenter', { buttons: 1 })
  await field('N18').trigger('mouseup')
  expect(wrapper.findAll('.entry.selected')).toHaveLength(4)
  await field('M18').trigger('contextmenu')
  await flushPromises()
  await page.get('[role="menu"]').findAll('[role="menuitem"]').find(b => b.text() === '字体颜色')!.trigger('click')
  await flushPromises()
  expect(picker().text()).toContain('4 个单元格')
  await choose('绿色')
  expect(field('M17').element.style.color).toBe('rgb(0, 176, 80)')
  expect(field('N18').element.style.color).toBe('rgb(0, 176, 80)')
  expect(field('N19').element.style.color).toBe('')
  await wrapper.get('.sheet').trigger('pointerdown')
  expect(quick().attributes('disabled')).toBeDefined()
  await field('R17-2').trigger('contextmenu')
  await flushPromises()
  await page.get('[role="menu"]').findAll('[role="menuitem"]').find(b => b.text() === '字体颜色')!.trigger('click')
  await flushPromises()
  await picker().get('input[type="color"]').setValue('#226644')
  await flushPromises()
  expect(field('R17-2').element.style.color).toBe('rgb(34, 102, 68)')
  expect(field('R17').element.style.color).toBe('')
  expect(form.transport?.check?.splits?.R).toEqual(['侧面'])
  const preview = render(form).wrapper
  expect(preview.find('[aria-label="字体颜色"]').exists()).toBe(false)
  expect(preview.get<HTMLElement>(appendix + ' [data-cell="R17-2"]').element.style.color).toBe('rgb(34, 102, 68)')
  expect(preview.get<HTMLElement>(appendix + ' [data-cell="M19"]').element.style.color).toBe('rgb(0, 0, 255)')
  await click('申请单')
  expect(wrapper.find('[aria-label="字体颜色"]').exists()).toBe(false)
})

it('fits new images by strip count, preserving the whole frame, manual control and legacy photos', () => {
  const photo = { src: '', width: 1600, height: 900, fitVersion: 2 as const }
  const report = 1140
  const base = photoBaseHeight()
  for (const count of [1, 2, 3, 4]) {
    const strip = Array<photos.TransportPhoto>(count).fill(photo)
    const slot = report / count
    const height = stripRows(strip, report) * 28
    const box = photoBox(photo, slot, height, height, count)
    expect(box.width).toBeCloseTo(count === 1 ? report * 0.52 : slot - 12)
    expect(box.width / box.height).toBeCloseTo(16 / 9)
    expect(box.centerX).toBeCloseTo(slot / 2)
    expect(box.top + box.height).toBeLessThanOrEqual(height)
  }
  const portrait = { ...photo, width: 450, height: 900 }
  const strip = [photo, portrait, photo, portrait]
  const height = stripRows(strip, report) * 28
  const landscape = photoBox(photo, report / 4, height, height, strip.length)
  const tall = photoBox(portrait, report / 4, height, height, strip.length)
  expect(landscape.centerY).toBeCloseTo(height / 2)
  expect(landscape.centerY).toBeCloseTo(tall.centerY)
  expect(tall.height).toBeCloseTo(report * 0.22)
  expect(tall.width).toBeCloseTo(tall.height / 2)
  const expanded = photoFit(photo, 1546, base)
  expect(expanded.width).toBeCloseTo(1224 * 0.52)
  expect(expanded.maxWidth).toBe(1546 - 12)
  expect(photoBox(photo, 1546, base, stripRows([photo], 1224) * 28).width).toBeCloseTo(expanded.width)
  const manual = { ...photo, placement: { x: 0, y: 0, scale: 1.5 } }
  expect(photoBox(manual, report, base, stripRows([manual], report) * 28).width).toBeCloseTo(report * 0.78)
  const legacy = { ...portrait, fitVersion: undefined, placement: { x: 7, y: 10, scale: 1.1 } }
  expect(photoBox(legacy, report / 2, base, 600, 2))
    .toEqual(photoBox(legacy, report / 2, base, 600))
})

it('keeps the same zoom in a stretched side-by-side row and bounds the image at all four edges', () => {
  const base = photoBaseHeight([28, 28, 28, 52, 28, 28, 28])
  expect(base).toBe(196)
  const photo = { src: '', width: 300, height: 400, placement: { x: 0, y: 0, scale: 2 } }
  expect(photoBox(photo, 300, base, stripRows([photo], 300) * 28).height).toBe(368)
  for (const x of [-800, 800]) {
    for (const y of [-400, 400]) {
      photo.placement = { x, y, scale: 0.25 }
      const height = stripRows([photo], 1224) * 28
      const box = photoBox(photo, 1224, base, height)
      expect(x < 0 ? box.left : 1224 - box.left - box.width).toBeCloseTo(6)
      expect(box.top).toBeGreaterThanOrEqual(0)
      expect(box.top + box.height).toBeLessThanOrEqual(height)
    }
  }
})

it('resizes all eight handles on the rotated axes and keeps the opposite point fixed', () => {
  const photo = { src: '', width: 300, height: 400, placement: { x: 4, y: 112, scale: 1, scaleY: 0.75, rotation: 30 } }
  const fit = photoFit(photo, 420, 196)
  const box = photoBox(photo, 420, 196, 520)
  const cos = Math.cos(Math.PI / 6), sin = Math.sin(Math.PI / 6)
  for (const x of [-1, 0, 1]) for (const y of [-1, 0, 1]) {
    if (!x && !y) continue
    const placement = resizePhoto(fit, photo.placement, box, { x, y }, 18 * (cos * x - sin * y), 18 * (cos * y + sin * x))
    const updated = photoBox({ ...photo, placement }, 420, 196, 520)
    expect(updated.width).toBeCloseTo(box.width + (x ? 18 : 0))
    expect(updated.height).toBeCloseTo(box.height + (y ? 18 : 0))
    expect(updated.centerX - box.centerX).toBeCloseTo(9 * (cos * x - sin * y))
    expect(updated.centerY - box.centerY).toBeCloseTo(9 * (cos * y + sin * x))
    expect(updated.rotation).toBe(30)
  }
})

it('allows vertical stretching at full cell width, including after a quarter turn', () => {
  for (const rotation of [0, 90, 180, 270]) {
    const turn = rotation % 180 !== 0
    const photo = { src: '', width: turn ? 200 : 800, height: turn ? 800 : 200,
      placement: { x: 0, y: 0, scale: 1, scaleY: turn ? 288 / 184 : 1, rotation } }
    const fit = photoFit(photo, 300, 196)
    const box = photoBox(photo, 300, 196, 400)
    expect(box.boundWidth).toBeCloseTo(288)
    const sign = rotation < 180 ? 1 : -1
    const placement = resizePhoto(fit, photo.placement, box, turn ? { x: sign, y: 0 } : { x: 0, y: sign }, 0, 30)
    const updated = photoBox({ ...photo, placement }, 300, 196, 400)
    expect(updated.boundHeight).toBeCloseTo(box.boundHeight + 30)
    expect(updated.boundWidth).toBeCloseTo(288)
  }
})

it('moves and resizes a single photo on a scaled sheet, supports cancel and resets without changing its notes', async () => {
  const form = reactive(blankApplication('2026-12-30'))
  form.description = '做运输报告'
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 300, height: 400, caption: '正面' }
  form.transportPhotos = [photo, { ...photo, caption: '背面' }]
  form.transportPhotoNotes = { 1: '外观检查' }
  const { wrapper } = render(form, true)
  const slot = wrapper.get('.photo-slot')
  const image = slot.get('img')
  expect(slot.findAll('.resize')).toHaveLength(8)
  const handle = slot.get('[aria-label="包装产品图 1 右下角等比缩放"]')
  const side = slot.get('[aria-label="包装产品图 1 下边调整高度"]')
  const rotate = slot.get('[aria-label="旋转包装产品图 1"]')
  const placement = () => form.transportPhotos![0]!.placement
  const originalRow = wrapper.get('.photo-strip').attributes('style')
  vi.spyOn(slot.element, 'getBoundingClientRect').mockReturnValue({ width: 150, left: 10, top: 20 } as DOMRect)
  const capture = vi.fn()
  for (const el of [image, handle, side, rotate]) Object.defineProperty(el.element, 'setPointerCapture', { value: capture })
  const pointer = async (target: { element: Element }, type: string, x: number, y: number) => {
    target.element.dispatchEvent(new PointerEvent(type, { bubbles: true, pointerId: 3, button: 0, clientX: x, clientY: y }))
    await nextTick()
  }
  await pointer(image, 'pointerdown', 10, 10)
  await pointer(image, 'pointermove', 25, 20)
  await pointer(image, 'pointerup', 25, 20)
  expect(capture).toHaveBeenCalledWith(3)
  expect(placement()).toEqual({ x: 30, y: 20, scale: 1 })
  await pointer(handle, 'pointerdown', 70, 90)
  await pointer(handle, 'pointermove', 90, 120)
  expect(placement()!.scale).toBeGreaterThan(1)
  expect(wrapper.get('.photo-strip').attributes('style')).not.toBe(originalRow)
  await pointer(handle, 'pointercancel', 90, 120)
  expect(placement()).toEqual({ x: 30, y: 20, scale: 1 })
  await slot.get('[aria-label="放大包装产品图 1"]').trigger('click')
  expect(placement()!.scale).toBe(1.1)
  await slot.get('[aria-label="缩小包装产品图 1"]').trigger('click')
  await slot.get('[aria-label="向左移动包装产品图 1"]').trigger('click')
  await image.trigger('keydown', { key: 'ArrowUp' })
  expect(placement()).toEqual({ x: 25, y: 19, scale: 1 })
  await handle.trigger('keydown', { key: 'ArrowRight' })
  expect(placement()!.scale).toBe(1.1)
  expect(form.transportPhotos[1]).toEqual({ ...photo, caption: '背面' })
  const preview = render(form).wrapper
  expect(preview.find('.photo-strip :is(button, [role="slider"])').exists()).toBe(false)
  expect(preview.get('.photo-frame').attributes('style')).toBe(wrapper.get('.photo-frame').attributes('style'))
  await slot.get('[aria-label="还原包装产品图 1"]').trigger('click')
  await pointer(rotate, 'pointerdown', 85, 4)
  await pointer(rotate, 'pointermove', 150, 69)
  await pointer(rotate, 'pointerup', 150, 69)
  expect(placement()!.rotation).toBeCloseTo(90)
  await pointer(side, 'pointerdown', 39, 69)
  await pointer(side, 'pointermove', 29, 69)
  await pointer(side, 'pointerup', 29, 69)
  expect(placement()!.scale).toBe(1)
  expect(placement()!.scaleY).toBeCloseTo(204 / 184)
  expect(slot.get('.photo-frame').attributes('style')).toContain('rotate(90deg)')
  await slot.get('[aria-label="还原包装产品图 1"]').trigger('click')
  expect(wrapper.get('.photo-strip').attributes('style')).toBe(originalRow)
  expect(form.transportPhotos[0]).toEqual(photo)
  expect(form.transportPhotoNotes).toEqual({ 1: '外观检查' })
})

it('uploads only confirmed photos from the toolbar to the current transport report', async () => {
  const form = reactive(blankApplication('2026-12-30'))
  const { wrapper, click } = render(form, true)
  expect(wrapper.text()).not.toContain('拍照上传')
  form.description = '做运输报告'
  await nextTick()
  expect(wrapper.findAll('[aria-label="填写范围"] button').map(b => b.text()))
    .toEqual(['左右并排', '申请单', '拍照上传', '运输报告'])
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 640, height: 480 }
  const read = vi.spyOn(photos, 'readTransportPhoto').mockResolvedValue(photo)
  onTestFinished(() => read.mockRestore())
  const page = new DOMWrapper(document.body)
  const choose = async (count: number) => {
    const file = page.get('[role="dialog"] input[multiple]')
    Object.defineProperty(file.element, 'files', { configurable: true, value: Array(count).fill(new File([], 'box.jpg')) })
    await file.trigger('change')
    await flushPromises()
  }
  const press = async (label: string) => {
    await page.findAll('[role="dialog"] button').find(b => b.text().includes(label))!.trigger('click')
    await flushPromises()
  }
  await click('申请单')
  await click('拍照上传')
  await choose(photos.photoLimit + 1)
  expect(page.get('[role="alert"]').text()).toContain('最多')
  expect(read).not.toHaveBeenCalled()
  await choose(1)
  expect(page.get('img[alt="第一组产品图 1"]').attributes('src')).toBe(photo.src)
  await page.get('[aria-label="第一组备注"]').setValue('取消后不保留')
  await press('取消')
  expect(form.transportPhotos).toBeUndefined()
  expect(form.remarks).toBe('')
  expect(wrapper.get('[aria-label="填写范围"] [aria-pressed="true"]').text()).toBe('申请单')
  await click('拍照上传')
  await choose(2)
  await press('添加到报告')
  expect(form.transportPhotos).toEqual(Array(2).fill({ ...photo, fitVersion: 2 }))
  expect(wrapper.get('[aria-label="填写范围"] [aria-pressed="true"]').text()).toBe('运输报告')
  expect(wrapper.findAll('.photo-strip img')).toHaveLength(2)
  const preview = render(form).wrapper
  expect(preview.text()).not.toContain('拍照上传')
  expect(preview.findAll('.photo-strip img')).toHaveLength(2)
})

it('keeps group notes below their own pictures in the preview and workbook without editing cover remarks', async () => {
  const form = reactive({ ...blankApplication('2026-12-30'), description: '做运输报告', remarks: '原备注' })
  const { click } = render(form, true)
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 200, height: 300 }
  const second = { ...photo, width: 120 }
  const read = vi.spyOn(photos, 'readTransportPhoto').mockResolvedValueOnce(second).mockResolvedValueOnce(photo)
  const batches = [{ group: 2, note: '外壳划痕' }, { group: 1, note: '包装完整' }]
  const limits: photos.NoteLimits[] = []
  vi.stubGlobal('fetch', vi.fn(async (_: string, init: RequestInit) => {
    const data = JSON.parse(String(init.body))
    if (data.action === 'start') {
      limits.push(data.noteLimits)
      return Response.json({ url: 'http://192.168.1.2:8186', addresses: [], expires: Date.now() + 300000 })
    }
    return Response.json(data.action === 'poll' ? { paired: true, photos: [photo], details: batches.shift() } : {})
  }))
  onTestFinished(() => { read.mockRestore(); vi.unstubAllGlobals() })
  await click('拍照上传')
  const page = new DOMWrapper(document.body)
  const notes = (group: string) => page.get<HTMLTextAreaElement>('[aria-label="' + group + '备注"]')
  const capture = async () => {
    await page.findAll('button').find(b => b.text() === '拍摄产品图')!.trigger('click')
    await flushPromises()
    await flushPromises()
  }
  await notes('第一组').setValue('电脑说明')
  await capture()
  expect(page.get('img[alt="第二组产品图 1"]').attributes('src')).toBe(second.src)
  expect(notes('第一组').element.value).toBe('电脑说明')
  expect(notes('第二组').element.value).toBe('外壳划痕')
  await capture()
  const max = photos.photoNoteLimit
  expect(limits).toEqual([{ 1: max - 5, 2: max }, { 1: max - 5, 2: max - 5 }])
  expect(notes('第一组').element.value).toBe('电脑说明\n包装完整')
  expect(form.remarks).toBe('原备注')
  expect(form.transportPhotos ?? []).toHaveLength(0)
  await notes('第二组').setValue('外壳右侧划痕')
  await page.findAll('button').find(b => b.text() === '添加到报告')!.trigger('click')
  await flushPromises()
  expect(form.transportPhotos).toEqual([{ ...photo, fitVersion: 2 }, { ...second, group: 2, fitVersion: 2 }])
  const preview = render(form).wrapper
  expect(preview.findAll('.photo-strip').map(strip => (strip.element as HTMLElement).style.gridRow))
    .toEqual(['7 / span 18', '33 / span 18'])
  expect(preview.find('.move-photo').exists()).toBe(false)
  expect(form.remarks).toBe('原备注')
  expect(form).toMatchObject({ transportPhotoNotes: { 1: '电脑说明\n包装完整', 2: '外壳右侧划痕' } })
  const upper = '第一组备注：电脑说明\n包装完整'
  const lower = '第二组备注：外壳右侧划痕'
  expect(preview.get('[data-cell="M25"]').text()).toBe(upper)
  expect(preview.get('[data-cell="M51"]').text()).toBe(lower)
  const dir = 'src/features/qa-engineering-tests/applications/'
  const parts = unzipSync(exportApplication(form, {
    template: unzipSync(readFileSync(dir + 'silverlit-engineering.xlsx')),
    variants: unzipSync(readFileSync(dir + 'checkbox-variants.zip')),
  }))
  const sheet = new DOMParser().parseFromString(strFromU8(parts['xl/worksheets/sheet1.xml']!), 'application/xml')
  expect(sheet.querySelector('c[r="A46"]')?.textContent).toBe('原备注')
  expect(sheet.querySelector('c[r="M25"]')?.textContent).toBe(upper)
  expect(sheet.querySelector('c[r="M51"]')?.textContent).toBe(lower)
  expect(sheet.querySelector('mergeCell[ref="M25:S26"]')).toBeTruthy()
  expect(sheet.querySelector('mergeCell[ref="M51:S51"]')).toBeTruthy()
})

it('reserves blank slots beside captions, then collapses an empty caption row without moving text between groups', async () => {
  const form = reactive(blankApplication('2026-12-30'))
  form.description = '做运输报告'
  const photo = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 640, height: 480 }
  form.transportPhotos = [
    { ...photo, group: 2, caption: '震箱后' }, photo, { ...photo, caption: '正面\n检查封条' }, photo, photo,
    { ...photo, caption: '背面' }, { ...photo, group: 2 },
  ]
  form.transportPhotoNotes = { 1: '包装', 2: '震箱' }
  const preview = render(form).wrapper.get(appendix)
  const captions = () => preview.findAll('.photo-captions').map(row => [
    row.attributes('data-cell'), row.findAll('span').map(cell => cell.text()),
  ])
  expect(captions()).toEqual([
    ['M14', ['', '正面\n检查封条', '', '']], ['M23', ['背面']], ['M38', ['震箱后', '']],
  ])
  expect(preview.get<HTMLElement>('.photo-captions').element.style.gridRow).toBe('span 2')
  expect(preview.get('[data-cell="M24"]').text()).toBe('第一组备注：包装')
  expect(preview.get('[data-cell="M39"]').text()).toBe('第二组备注：震箱')
  expect(preview.find('button, input, textarea').exists()).toBe(false)
  form.transportPhotos[2]!.caption = '   '
  await nextTick()
  expect(captions()).toEqual([['M21', ['背面']], ['M36', ['震箱后', '']]])
  expect(preview.get('[data-cell="M22"]').text()).toBe('第一组备注：包装')
  expect(preview.get('[data-cell="M37"]').text()).toBe('第二组备注：震箱')
})

it('groups photo batches on the current application and keeps the first note separate from cover remarks', async () => {
  const box = { src: 'data:image/jpeg;base64,/9j/2Q==', width: 300, height: 220 }
  const toy = { ...box, width: 200 }
  const form = reactive({ ...blankApplication('2026-12-30'), description: '做运输报告', factoryId: 'huakang-a' as const,
    customer: '客户甲', product: '小象', sku: 'QA-32', reportNumber: 'Q20261230003', remarks: '原备注',
    transportPhotos: Array(photos.photoLimit - 2).fill(toy) })
  const { click } = render(form, true)
  const read = vi.spyOn(photos, 'readTransportPhoto').mockResolvedValueOnce(toy).mockResolvedValue(box)
  onTestFinished(() => read.mockRestore())
  await click('拍照上传')
  const dialog = new DOMWrapper(document.body).get('[role="dialog"]')
  expect(dialog.get('optgroup').attributes('label')).toContain('华康 A')
  expect(dialog.get('button[aria-label="选择客户名称"]').text()).toBe('全部客户')
  for (const label of ['客户甲', '小象 / QA-32', '产品报告编号', 'Q20261230003']) expect(dialog.text()).toContain(label)
  const drop = async (name: string) => {
    await dialog.get('section[aria-label="' + name + '"]').trigger('drop', { dataTransfer: { files: [new File([], 'test.jpg')] } })
    await flushPromises()
  }
  for (const label of ['第一组产品图', '第二组产品图']) {
    const zone = dialog.get('section[aria-label="' + label + '"]')
    expect(zone.get('strong').text()).toBe('选择拍照的产品图片')
    expect(zone.text()).toContain('产品全貌、测试部位、细节、异常')
    expect(zone.text()).toContain('拍摄产品图')
    expect(zone.text()).toContain('选择产品图')
  }
  await drop('第二组产品图')
  await drop('第一组产品图')
  await drop('第二组产品图')
  expect(dialog.get('[role="alert"]').text()).toContain('最多')
  expect(read).toHaveBeenCalledTimes(2)
  await dialog.get('[aria-label="移除第一组产品图 1"]').trigger('click')
  expect(dialog.get('[aria-label="第一组产品图"] strong').text()).toBe('选择拍照的产品图片')
  expect(dialog.get('[aria-label="第二组产品图"] strong').text()).toBe('已选 1 张产品图')
  await drop('第一组产品图')
  await dialog.get('[aria-label="第一组备注"]').setValue('  确认外箱  ')
  expect(form.remarks).toBe('原备注')
  expect(form.transportPhotos).toHaveLength(photos.photoLimit - 2)
  await dialog.findAll('button').find(button => button.text() === '添加到报告')!.trigger('click')
  expect(form.transportPhotos).toHaveLength(photos.photoLimit)
  expect(form.transportPhotos.slice(-2)).toEqual([{ ...box, fitVersion: 2 }, { ...toy, group: 2, fitVersion: 2 }])
  expect(form.transportPhotos[0]).toEqual(toy)
  expect(form.remarks).toBe('原备注')
  expect(form).toMatchObject({ transportPhotoNotes: { 1: '确认外箱' } })
})

it('shows both halves in a transport record and lets the reader inspect either side and return', async () => {
  const form = { ...blankApplication('2026-12-29'), description: '苹果做运输报告', items: [31, 32, 36, 39] }
  const { wrapper, visible, click } = render(form)
  expect(visible(cover)).toBe(true)
  expect(visible(appendix)).toBe(true)
  expect(visible(reportPane)).toBe(false)
  const report = wrapper.get(appendix)
  expect(report.find('input, textarea, select, [contenteditable="true"]').exists()).toBe(false)
  expect([20, 21, 22, 23].map(row => report.get(`[data-cell="M${row}"]`).text()))
    .toEqual(['投掷 TOY DROP', '老化 AGING', '运输（震箱）Vibration Test', '掷箱（投箱）Carton Drop'])

  await click('运输报告')
  expect(visible(cover)).toBe(false)
  expect(visible(appendix)).toBe(true)
  await click('申请单')
  expect(visible(cover)).toBe(true)
  expect(visible(appendix)).toBe(false)
  await click('左右并排')
  await click('查看整页')
  expect(visible(cover)).toBe(true)
  expect(visible(appendix)).toBe(true)
  await click('还原大小')
  expect(visible(appendix)).toBe(true)
})

it('scrolls both forms together and returns to the first column after switching views', async () => {
  const form = reactive({ ...blankApplication('2026-12-29'), description: '运输报告' })
  const { wrapper, visible, click, field } = render(form, true)
  const viewport = wrapper.get<HTMLElement>('[aria-label="首页"]')
  expect(viewport.attributes('tabindex')).toBe('0')
  expect(viewport.find(appendix).exists()).toBe(true)
  expect(viewport.find(cover).exists()).toBe(true)
  expect(visible(reportPane)).toBe(false)
  viewport.element.scrollLeft = 220
  await field('R18').setValue('外箱完好')
  expect(viewport.element.scrollLeft).toBe(220)
  await click('运输报告')
  await click('左右并排')
  expect(viewport.element.scrollLeft).toBe(0)
  expect(field('R18').element.value).toBe('外箱完好')
})

it('keeps the whole sheet scrollable after widening the editor and exposes the last column at the end', async () => {
  let resize!: (width: number) => void
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: (entries: { contentRect: { width: number } }[]) => void) {
      resize = width => callback([{ contentRect: { width } }])
    }
    observe() {}
    disconnect() {}
  })
  onTestFinished(() => { vi.unstubAllGlobals() })
  const { wrapper, click } = render({ ...blankApplication('2026-12-29'), description: '运输报告' }, true)
  const viewport = wrapper.get<HTMLElement>('[aria-label="首页"]')
  const sheetWidth = () => parseFloat(viewport.get<HTMLElement>('.paper').element.style.width)
  for (const width of [831, 1539]) {
    resize(width)
    await new Promise(requestAnimationFrame)
    expect(sheetWidth()).toBeGreaterThan(width)
  }
  const report = viewport.get<HTMLElement>(appendix).element
  const scale = Number(report.style.transform.match(/scale\(([^)]+)\)/)?.[1])
  expect(parseFloat(report.style.left) + parseFloat(report.style.width) * scale).toBeCloseTo(sheetWidth(), 1)
  await click('原始大小')
  expect(sheetWidth()).toBeGreaterThan(1539)
  await click('适合宽度')
  expect(sheetWidth()).toBeLessThanOrEqual(1539)
})

it('keeps reordered measurements with their own tests and clears previous record data', async () => {
  const form = blankApplication('2026-05-03')
  form.description = '做老化、运输测试'
  form.testPlan = [[47, 57], [{ id: 65, name: '开合耐磨' }, 29]]
  form.items = [29, 57, 65]
  form.samples = { E19: '3pcs', K19: '6pcs', K65: '1CTN', E20: '未选数量' }
  form.results = { F19: 'ACC', L19: 'Rej', L65: '参考' }
  form.transport = { size: { R: '外箱 30 cm' }, 'test:65': { O: '0', P: '2', R: '开合处有磨痕' } }
  const { wrapper } = render(form)
  const report = wrapper.get(appendix)
  const row = (n: number) => ['M', 'N', 'S'].map(col => report.get(`[data-cell="${col}${n}"]`).text())
  expect(row(20)).toEqual([expect.stringMatching(/安全性.*外观/), '3pcs', 'ACC'])
  expect(row(21)).toEqual(['开合耐磨', '1CTN', '参考'])
  expect(row(22)).toEqual(['外观 AESTHETICS', '6pcs', 'Rej'])
  expect(report.get('[data-cell="R18"]').text()).toBe('外箱 30 cm')
  expect(report.get('[data-cell="O21"]').text()).toBe('0')
  expect(report.get('[data-cell="P21"]').text()).toBe('2')
  expect(report.get('[data-cell="R21"]').text()).toBe('开合处有磨痕')
  expect(report.find('input, textarea, select').exists()).toBe(false)
  expect(report.text()).not.toMatch(/拉力|未选数量/)

  await wrapper.setProps({ form: { ...blankApplication('2026-05-04'), description: '做运输报告' } })
  expect(wrapper.get(appendix).text()).toContain('测试前检查')
  expect(wrapper.get(appendix).text()).not.toMatch(/外观|开合耐磨|pcs|CTN|ACC|Rej|外箱 30 cm|开合处有磨痕/)
  await wrapper.setProps({ form: blankApplication('2026-05-05') })
  expect(wrapper.find(appendix).exists()).toBe(false)
})

it('combines the sample quantity with a picked code in a linked row, split field and read-only preview', async () => {
  vi.stubGlobal('localStorage', { getItem: () => null })
  onTestFinished(() => { vi.unstubAllGlobals() })
  const form = reactive(blankApplication('2026-12-30'))
  form.description = '运输报告'
  form.items = [31]
  form.transport = { 'test:31': { splits: { N: [''] } } }
  const { field } = render(form, true)
  const page = new DOMWrapper(document.body)
  if (!HTMLElement.prototype.scrollIntoView) {
    HTMLElement.prototype.scrollIntoView = vi.fn()
    onTestFinished(() => { Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView') })
  }
  async function pickAcc(address: string) {
    await field(address).trigger('click')
    await flushPromises()
    const list = page.get('[role="listbox"]')
    await list.findAll('[role="option"]').find(el => el.text() === 'ACC 合格')!.trigger('click')
    await flushPromises()
    await field(address).trigger('keydown', { key: 'Escape' })
    await flushPromises()
  }
  await field('N20').setValue('2')
  await field('N20').trigger('blur')
  expect(form.samples.K21).toBe('2pcs')
  await pickAcc('N20')
  expect(form.samples.K21).toBe('2ACC')
  await field('N20-2').setValue('22')
  await pickAcc('N20-2')
  expect(form.samples.K21).toBe('2ACC')
  expect(form.transport['test:31']?.splits?.N).toEqual(['22ACC'])
  const preview = render(form).wrapper.get(appendix)
  expect(preview.get('[data-cell="N20"]').text()).toBe('2ACC')
  expect(preview.get('[data-cell="N20-2"]').text()).toBe('22ACC')
})

it('adds the editable report as the request changes and shares measurements with the application', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  const { wrapper, visible, click, field: right } = render(form, true)
  expect(wrapper.find(appendix).exists()).toBe(false)
  form.description = '做运输测试报告'
  await nextTick()
  expect(visible(cover)).toBe(true)
  expect(visible(appendix)).toBe(true)
  await right('R18').setValue('外箱尺寸待确认')
  expect(form.transport?.['size']?.R).toBe('外箱尺寸待确认')
  await wrapper.get('[data-test-id="31"] input[type="checkbox"]').setValue(true)

  const left = (label: string) => wrapper.get<HTMLInputElement>(`[data-test-id="31"] input[aria-label$="${label}"]`)
  await left('S/S 数量').setValue('3pcs')
  await left('S/S 数量').trigger('blur')
  await left('Result 结果').setValue('ACC')
  expect(right('N20').element.value).toBe('3pcs')
  expect(right('S20').element.value).toBe('ACC')
  await right('N20').setValue('1CTN')
  await right('S20').setValue('参考')
  expect(left('S/S 数量').element.value).toBe('1CTN')
  expect(left('Result 结果').element.value).toBe('参考')

  await right('O20').setValue('0')
  await right('R20').setValue('纸箱完好')
  expect(right('R18').element.value).toBe('外箱尺寸待确认')
  expect(form.transport?.['test:31']).toEqual({ O: '0', R: '纸箱完好' })
  await click('运输报告')
  expect(visible(cover)).toBe(false)
  expect(right('R20').element.value).toBe('纸箱完好')
  await click('申请单')
  expect(visible(appendix)).toBe(false)
  await click('左右并排')
  expect(right('R20').element.value).toBe('纸箱完好')
  form.description = '无需做运输测试报告'
  await nextTick()
  expect(visible(cover)).toBe(true)
  expect(wrapper.find(appendix).exists()).toBe(false)
})

it('adds editable rows immediately above the photo caption and keeps the shortcut out of previews', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  const { wrapper, field, addAt } = render(form, true)
  expect(wrapper.get('[data-cell="M16"] > span').text()).toBe('包装产品图')
  expect(wrapper.find('[data-cell="M15"] input').exists()).toBe(false)
  await addAt('图片区向下')
  expect(document.activeElement).toBe(field('M15').element)
  for (const col of 'MNOPQRS') expect(field(col + '15').element.value).toBe('')
  await field('M15').setValue('检查封箱')
  await field('N15').setValue('2CTN')
  await addAt('图片区向下')
  expect(document.activeElement).toBe(field('M16').element)
  expect(field('M15').element.value).toBe('检查封箱')
  expect(wrapper.get('[data-cell="M17"] > span').text()).toBe('包装产品图')
  expect(field('M18').element.value).toBe('测试前检查')
  const preview = render(form).wrapper.get(appendix)
  expect(preview.find('button').exists()).toBe(false)
  expect(preview.get('[data-cell="M15"]').text()).toBe('检查封箱')
  expect(preview.get('[data-cell="N15"]').text()).toBe('2CTN')
  expect(preview.get('[data-cell="M17"]').text()).toBe('包装产品图')
})

it('adds above the photo shortcuts without moving the existing photo entries or footer', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  const { wrapper, field, addAt } = render(form, true)
  const up = wrapper.get('[aria-label="图片区向上添加单元格"]')
  expect(up.attributes('title')).toBe('图片区向上添加单元格')
  expect(wrapper.get('[aria-label="图片区向下添加单元格"]').attributes('title')).toBe('图片区向下添加单元格')
  await addAt('图片区向下')
  await field('M15').setValue('外箱')
  await addAt('图片区向上')
  expect(document.activeElement).toBe(field('M14').element)
  for (const col of 'MNOPQRS') expect(field(col + '14').element.value).toBe('')
  await field('M14').setValue('内盒')
  await addAt('图片区向上')
  expect(document.activeElement).toBe(field('M13').element)
  expect(field('M14').element.value).toBe('内盒')
  expect(field('M15').element.value).toBe('外箱')
  expect(wrapper.get('[data-cell="M16"] > span').text()).toBe('包装产品图')
  expect(wrapper.get('[aria-label="表尾向上添加单元格"]').element.parentElement?.style.gridRow).toBe('37 / span 1')
  const preview = render(form).wrapper.get(appendix)
  expect(preview.get('[data-cell="M14"]').text()).toBe('内盒')
  expect(preview.find('button').exists()).toBe(false)
  for (const row of [13, 14]) {
    await wrapper.get(`button[aria-label="删除单元格 第${row}行"]`).trigger('click')
    await flushPromises()
  }
  expect(document.activeElement).toBe(wrapper.get('[aria-label="图片区向上添加单元格"]').element)
  expect(field('M15').element.value).toBe('外箱')
})

it('appends footer rows from the right margin and keeps the photo shortcut independent', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  const { wrapper, field, addAt } = render(form, true)
  const add = async (row: number) => {
    await addAt('表尾向下')
    expect(document.activeElement).toBe(field('M' + row).element)
    expect(wrapper.find(`button[aria-label="删除单元格 第${row}行"]`).exists()).toBe(true)
  }
  expect(wrapper.get('[data-add-area="footer"]').element.parentElement?.style.gridRow).toBe('37 / span 1')
  await add(37)
  for (const col of 'MNOPQRS') expect(field(col + '37').element.value).toBe('')
  expect(wrapper.get<HTMLElement>(appendix).element.style.gridTemplateRows.split(' ')[36]).toBe('28px')
  await field('M37').setValue('表尾检查')
  await field('N37').setValue('3pcs')
  await addAt('图片区向下')
  await add(38)
  await add(39)
  expect(field('M37').element.value).toBe('表尾检查')
  expect(field('N37').element.value).toBe('3pcs')
  expect(field('M38').element.value).toBe('')
  expect(wrapper.find('[data-cell="M35"] input').exists()).toBe(false)
  expect(wrapper.get('[data-cell="M16"] > span').text()).toBe('包装产品图')
  const preview = render(form).wrapper.get(appendix)
  expect(preview.get('[data-cell="M37"]').text()).toBe('表尾检查')
  expect(preview.get('[data-cell="M36"]').text()).toBe('')
  expect(preview.find('button').exists()).toBe(false)
})

it('fills the selected manual item next to its sample first, then collects and appends below it', async () => {
  const storage = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, text: string) => storage.set(key, text),
  })
  onTestFinished(() => { vi.unstubAllGlobals() })
  if (!HTMLElement.prototype.scrollIntoView) {
    HTMLElement.prototype.scrollIntoView = vi.fn()
    onTestFinished(() => { Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView') })
  }
  const form = reactive(blankApplication('2026-12-30'))
  form.description = '做运输报告'
  form.transportPickMode = true
  const { field, addAt } = render(form, true)
  const page = new DOMWrapper(document.body)
  await addAt('表尾向上')
  await field('N37').setValue('556Rej')
  expect(field('M37').attributes('role')).toBe('combobox')
  expect(field('M37').attributes('readonly')).toBeUndefined()
  async function choose(text: string) {
    await field('M37').trigger('click')
    await flushPromises()
    const menu = page.get('[role="listbox"]')
    expect(menu.text()).toContain('从当前行开始')
    await menu.findAll('[role="option"]').find(item => item.text() === text)!.trigger('click')
    await flushPromises()
  }
  await choose('投掷 TOY DROP')
  expect(field('M37').element.value).toBe('投掷 TOY DROP')
  await choose('添加并收录')
  const dialog = page.get('[role="dialog"]')
  await dialog.get('input').setValue('外箱复查')
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(applicationOptions({ userId: 'qa', factoryId: 'huaxing' }, 'transportItem').read().has('外箱复查')).toBe(true)
  await choose('外箱复查')
  expect(['M17', 'M37', 'N37', 'M38', 'M39'].map(ref => field(ref).element.value))
    .toEqual(['测试前检查', '投掷 TOY DROP', '556Rej', '外箱复查', '外箱复查'])
  await field('M38').setValue('手填修改')
  const preview = render(form).wrapper.get(appendix)
  expect(preview.get('[data-cell="M38"]').text()).toBe('手填修改')
  expect(preview.find('[role="combobox"]').exists()).toBe(false)
})

it('places all add actions outside the cells and keeps the right margin clear of row deletion buttons', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  for (let i = 0; i < 4; i++) addTransportRow(form, 'photo')
  const { wrapper, field } = render(form, true)
  expect(wrapper.get('[data-cell="M19"]').text()).toBe('包装产品图')
  const actions = () => wrapper.findAll(`${appendix} > .row-add button`)
  const rows = () => actions().map(b => b.element.parentElement?.style.gridRow)
  expect(wrapper.find('[data-cell] [data-add-area]').exists()).toBe(false)
  expect(actions().map(b => b.attributes('aria-label'))).toEqual([
    '图片区向上添加单元格', '图片区向下添加单元格', '表尾向上添加单元格', '表尾向下添加单元格',
  ])
  expect(rows()).toEqual(['14 / span 1', '15 / span 1', '40 / span 1', '40 / span 1'])
  for (let i = 0; i < 6; i++) addTransportRow(form, 'footerAbove')
  await nextTick()
  expect(rows().slice(-2)).toEqual(['40 / span 1', '40 / span 1'])
  expect(field('M35').element.value).toBe('')
  expect(field('M40').element.value).toBe('')
  expect(wrapper.get<HTMLElement>('[aria-label="删除单元格 第40行"]').element.style.gridRow).toBe('40 / span 1')
})

it('pairs footer actions below the caption and restores focus to the matching action on deletion', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  const { wrapper, field, addAt } = render(form, true)
  const caption = wrapper.get('[data-cell="M16"]')
  expect(caption.text()).toBe('包装产品图')
  expect(caption.find('button').exists()).toBe(false)
  expect(wrapper.find('[data-cell="M46"] button, [data-cell="M47"] button').exists()).toBe(false)
  const upperButton = () => wrapper.get('[aria-label="表尾向上添加单元格"]')
  const lowerButton = () => wrapper.get('[aria-label="表尾向下添加单元格"]')
  expect(upperButton().attributes('title')).toBe('表尾向上添加单元格')
  expect(lowerButton().attributes('title')).toBe('表尾向下添加单元格')
  expect(upperButton().element.parentElement?.style.gridRow).toBe('37 / span 1')
  await addAt('表尾向上')
  expect(document.activeElement).toBe(field('M37').element)
  for (const col of 'MNOPQRS') expect(field(col + '37').element.value).toBe('')
  await field('M37').setValue('上方第一行')
  await addAt('表尾向下')
  await field('M38').setValue('下方第一行')
  await addAt('表尾向上')
  expect(document.activeElement).toBe(field('M36').element)
  expect(field('M37').element.value).toBe('上方第一行')
  expect(field('M38').element.value).toBe('下方第一行')
  const preview = render(form).wrapper.get(appendix)
  expect(preview.get('[data-cell="M37"]').text()).toBe('上方第一行')
  expect(preview.get('[data-cell="M46"]').text()).toBe('')
  expect(preview.find('button').exists()).toBe(false)
  expect(preview.get('[data-cell="M38"]').text()).toBe('下方第一行')
  for (const row of [36, 37]) {
    await wrapper.get(`button[aria-label="删除单元格 第${row}行"]`).trigger('click')
    await flushPromises()
    if (row === 37) {
      expect(document.activeElement).toBe(upperButton().element)
      expect(field('M37').element.value).toBe('下方第一行')
    }
  }
  await wrapper.get('[aria-label="删除单元格 第37行"]').trigger('click')
  await flushPromises()
  expect(document.activeElement).toBe(lowerButton().element)
  await addAt('表尾向下')
  expect(document.activeElement).toBe(field('M37').element)
})

it('shows row-end delete buttons for every linked test, including same-named and custom tests', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  form.transportPickMode = true
  form.testPlan = [[57, { id: 65, name: '自定义检查' }], [29]]
  form.items = [57, 65, 29]
  form.samples = { E19: '3pcs', K19: '6pcs' }
  form.results = { F19: 'ACC', L19: 'Rej' }
  form.transport = { 'test:57': { R: '安全检查' }, 'test:29': { R: '可靠性检查' } }
  const { wrapper, field } = render(form, true)
  const buttons = () => wrapper.findAll<HTMLButtonElement>('button[aria-label^="删除单元格"]')
  expect(buttons().map(b => b.element.style.gridRow)).toEqual([17, 18, 19, 20].map(row => row + ' / span 1'))
  await buttons()[1]!.trigger('click')
  await flushPromises()
  expect(field('M18').element.value).toContain('自定义检查')
  expect(field('R19').element.value).toBe('可靠性检查')
  expect(form.transport).toEqual({ 'test:29': { R: '可靠性检查' } })
  await buttons()[1]!.trigger('click')
  await flushPromises()
  expect(field('M18').element.value).toBe('外观 AESTHETICS')
  await buttons()[1]!.trigger('click')
  await flushPromises()
  expect(buttons()).toHaveLength(1)
  expect(form.items).toEqual([57, 65, 29])
  expect(form.samples).toEqual({ E19: '3pcs', K19: '6pcs' })
  expect(form.results).toEqual({ F19: 'ACC', L19: 'Rej' })
  expect(render(form).wrapper.get(appendix).find('button').exists()).toBe(false)
})

it('offers one-click deletion for the six inspection rows and a way to bring the picker back', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  form.items = [31, 32, 36]
  const { wrapper, field } = render(form, true)
  const buttons = () => wrapper.findAll('button[aria-label^="删除单元格"]')
  expect(buttons()).toHaveLength(6)
  for (let count = 6; count > 0; count--) {
    await wrapper.get('button[aria-label="删除单元格 第17行"]').trigger('click')
    await flushPromises()
    expect(buttons()).toHaveLength(count - 1)
  }
  expect(wrapper.get('[data-cell="M16"]').text()).toContain('包装产品图')
  expect(wrapper.find('[data-cell="M17"] input').exists()).toBe(false)
  expect(wrapper.findAll(`${appendix} > .row-add button`)).toHaveLength(4)
  const preview = render(form).wrapper.get(appendix)
  expect(preview.get('[data-cell="M16"]').text()).toBe('包装产品图')
  expect(preview.find('button').exists()).toBe(false)
  await wrapper.get('.restore-check').trigger('click')
  await flushPromises()
  expect(field('M17').element.value).toBe('测试前检查')
  expect(field('M17').attributes('role')).toBe('combobox')
  expect(buttons()).toHaveLength(1)
  expect(form.items).toEqual([31, 32, 36])
})

it('keeps the caption above the blank area and footer after removing the only inspection row', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  form.transportPickMode = true
  const { wrapper, field } = render(form, true)
  await wrapper.get('[aria-label="表尾向下添加单元格"]').trigger('click')
  await field('M37').setValue('保留表尾')
  await wrapper.get('button[aria-label="删除单元格 第17行"]').trigger('click')
  await flushPromises()
  expect(wrapper.get('[data-cell="M16"]').text()).toContain('包装产品图')
  expect(field('M37').element.value).toBe('保留表尾')
  expect(document.activeElement).toBe(wrapper.get('.restore-check').element)
})

it('deletes just the clicked added row without a confirmation even when the result column is merged', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  form.items = [31]
  const { wrapper, field, addAt } = render(form, true)
  const page = new DOMWrapper(document.body)
  const choose = async (label: string) => {
    await page.get('[role="menu"]').findAll('[role="menuitem"]').find(item => item.text() === label)!.trigger('click')
    await flushPromises()
  }
  expect(wrapper.findAll('button[aria-label^="删除单元格"]')).toHaveLength(4)
  await addAt('图片区向下')
  await addAt('图片区向下')
  await field('M15').setValue('保留项目')
  await field('S15').setValue('ACC')
  await field('M16').setValue('临时项目')
  await field('S15').trigger('contextmenu')
  await flushPromises()
  await choose('向下合并')
  expect(wrapper.find('[data-cell="S16"]').exists()).toBe(false)
  expect(wrapper.findAll('button[aria-label^="删除单元格"]')).toHaveLength(6)
  const remove = wrapper.get('button[aria-label="删除单元格 第16行"]')
  expect(remove.attributes('aria-haspopup')).toBeUndefined()
  await remove.trigger('click')
  await flushPromises()
  expect(page.find('[role="menu"], [role="dialog"]').exists()).toBe(false)
  expect(field('M15').element.value).toBe('保留项目')
  expect(field('S15').element.value).toBe('ACC')
  expect(wrapper.get('[data-cell="M16"] > span').text()).toBe('包装产品图')
  expect(form.transport?.['extra:2']).toBeUndefined()
  expect(form.transportMerges).toBeUndefined()
  expect(form.items).toEqual([31])
})

it('opens a blank description via its arrow, fills it first and appends subsequent choices below', async () => {
  const entries = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, text: string) => entries.set(key, text),
  })
  onTestFinished(() => { vi.unstubAllGlobals() })
  const choices = applicationOptions({ userId: 'qa', factoryId: 'huaxing' }, 'description')
  choices.add('666')
  choices.add('做运输报告')
  const form = reactive(blankApplication('2026-12-30'))
  form.description = '做运输报告'
  form.transportPickMode = true
  form.transportRows = [{ key: 'extra:1', after: 'check', item: '包装尺寸 Master Carton Size' }]
  const { wrapper, field } = render(form, true)
  const page = new DOMWrapper(document.body)
  async function choose(text: string) {
    await wrapper.get('[data-cell="R17"] button[aria-label="选择描述"]').trigger('keydown', { key: 'Enter' })
    await flushPromises()
    const menu = page.get('[role="menu"]')
    expect(menu.text()).toContain('依次填入下方')
    await menu.findAll('[role="menuitem"]').find(item => item.text() === text)!.trigger('click')
    await flushPromises()
  }
  await field('R17').trigger('click')
  await field('R17').trigger('keydown', { key: 'Enter' })
  expect(wrapper.get('[data-cell="R17"] button[aria-label="选择描述"]').attributes('disabled')).toBeUndefined()
  expect(page.find('[role="menu"]').exists()).toBe(false)
  await choose('做运输报告')
  expect(field('R17').element.value).toBe('做运输报告')
  expect(field('R18').element.value).toBe('')
  expect(page.find('[role="menu"]').exists()).toBe(false)
  await field('R17').trigger('keydown', { key: 'Enter' })
  await flushPromises()
  await page.get('[role="menu"]').findAll('[role="menuitem"]').find(item => item.text() === '666')!.trigger('click')
  await flushPromises()
  expect(field('R18').element.value).toBe('666')
  expect(field('M18').element.value).toContain('包装尺寸')
  await choose('做运输报告')
  await choose('666')
  await choose('添加并收录')
  const dialog = page.get('[role="dialog"]')
  await dialog.get('textarea').setValue('包装完好')
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(['R17', 'R18', 'R19', 'R20', 'R21'].map(ref => field(ref).element.value))
    .toEqual(['做运输报告', '666', '做运输报告', '666', '包装完好'])
  expect(choices.read().has('包装完好')).toBe(true)
  await field('R17').setValue('')
  await choose('添加并收录')
  const add = page.get('[role="dialog"]')
  await add.get('textarea').setValue('外箱平整')
  await add.get('form').trigger('submit')
  await flushPromises()
  expect(choices.read().has('外箱平整')).toBe(true)
  expect(field('R17').element.value).toBe('外箱平整')
  expect(field('R18').element.value).toBe('666')
  expect(wrapper.find('[data-cell="R22"] input').exists()).toBe(false)
  await field('R19').setValue('自行修改')
  expect(field('R19').element.value).toBe('自行修改')
  expect(form.description).toBe('做运输报告')
  expect(render(form).wrapper.get('[data-cell="R21"]').text()).toBe('包装完好')
})

it.each(['向上合并', '向下合并', '拆分单元格'])('allows %s immediately on R17 in a new transport report', async name => {
  const form = reactive(blankApplication('2026-12-30'))
  form.transportPickMode = true
  form.description = '做运输报告'
  const { wrapper, field } = render(form, true)
  const page = new DOMWrapper(document.body)
  async function choose(label: string) {
    await wrapper.get('button[aria-label="R17 单元格操作"]').trigger('click')
    await flushPromises()
    const option = page.get('[role="menu"]').findAll('[role="menuitem"]').find(item => item.text() === label)!
    expect(option.attributes('aria-disabled')).not.toBe('true')
    await option.trigger('click')
    await flushPromises()
    expect(page.find('[role="menu"]').exists()).toBe(false)
  }
  await field('R17').setValue('开箱')
  await choose(name)
  expect(wrapper.get('[data-cell="M16"]').text()).toContain('包装产品图')
  expect(field('R17').element.value).toBe('开箱')
  if (name === '拆分单元格') {
    expect(form.transportRows).toBeUndefined()
    expect(wrapper.find('[data-cell="R18"] input').exists()).toBe(false)
    expect(document.activeElement).toBe(field('R17-2').element)
    await field('R17-2').setValue('复查')
    expect(form.transport?.check?.splits?.R).toEqual(['复查'])
    expect(field('R17').element.value).toBe('开箱')
    const preview = render(form).wrapper.get(appendix)
    expect(preview.get('[data-cell="R17-2"]').text()).toBe('复查')
    expect(preview.get<HTMLElement>('[data-cell="R17-2"]').element.style.gridRow).toBe('17')
    expect(preview.get<HTMLElement>('[data-cell="R17"]').element.style.width).toBe('50%')
    await choose('拆分单元格')
    expect(field('R17-2').element.value).toBe('')
    expect(field('R17-3').element.value).toBe('复查')
  } else {
    expect(form.transportRows).toHaveLength(1)
    expect(wrapper.find('[data-cell="R18"]').exists()).toBe(false)
    await field('R17').setValue('已检查')
    expect(form.transport?.check?.R).toBe('已检查')
    expect(render(form).wrapper.get('[data-cell="R17"]').text()).toBe('已检查')
    await choose('拆分单元格')
    expect(field(name === '向上合并' ? 'R18' : 'R17').element.value).toBe('已检查')
    expect(field(name === '向上合并' ? 'R17' : 'R18').element.value).toBe('')
  }
})

it('offers choices in the editable appendix and preserves the covered cells when splitting or adding rows', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '运输报告'
  form.items = [31]
  const { wrapper, field } = render(form, true)
  const page = new DOMWrapper(document.body)
  const action = async (name: string) => {
    await flushPromises()
    const menu = page.get('[role="menu"]')
    const item = menu.findAll('[role="menuitem"]').find(el => el.text() === name)
    expect(item, name).toBeDefined()
    await item!.trigger('click')
    await flushPromises()
  }
  const edit = (ref: string) => wrapper.get(`button[aria-label="${ref} 单元格操作"]`).trigger('click')
  for (const ref of ['M17', 'N17', 'O17', 'P17', 'Q17', 'S17', 'N20', 'O20', 'P20']) {
    expect(field(ref).attributes('role')).toBe('combobox')
  }
  await field('P17').setValue('2')
  await field('O17').trigger('contextmenu')
  await action('向右合并')
  expect(page.get('[role="alert"]').text()).toContain('已填写')
  expect(field('P17').element.value).toBe('2')
  await field('P17').setValue('')
  await action('向右合并')
  expect(wrapper.find('[data-cell="P17"]').exists()).toBe(false)
  await field('O17').trigger('keydown', { key: 'F10', shiftKey: true })
  await action('向下合并')
  expect(wrapper.find('[data-cell="P18"]').exists()).toBe(false)
  const preview = render(form).wrapper.get(appendix)
  expect(preview.find('[data-cell="P18"]').exists()).toBe(false)
  expect(preview.find('input, button').exists()).toBe(false)
  await edit('O17')
  await action('拆分单元格')
  expect(field('P18').element.value).toBe('')
  await edit('M18')
  await action('在下方添加行')
  for (const ref of ['N19', 'O19', 'P19']) expect(field(ref).attributes('role')).toBe('combobox')
  for (const ref of ['N19', 'O19', 'P19', 'Q19', 'R19', 'S19']) {
    await field(ref).trigger('click')
    await field(ref).trigger('keydown', { key: 'Enter' })
    expect(field(ref).attributes('aria-expanded'), ref).toBe('false')
  }
  await field('M19').setValue('封箱检查')
  await field('N19').setValue('2CTN')
  expect(field('M20').element.value).toContain('包装重量')
  expect(form.transport?.['extra:1']).toMatchObject({ M: '封箱检查', N: '2CTN' })
  await edit('S19')
  await action('删除新增行')
  expect(page.find('[role="menu"], [role="dialog"]').exists()).toBe(false)
  expect(field('M19').element.value).toContain('包装重量')
  expect(form.transportRows).toBeUndefined()
})

it('validates defects in added columns and only links the original sample field to the cover', async () => {
  const form = reactive(blankApplication('2026-12-30'))
  form.description = '运输报告'
  form.items = [31]
  form.samples.K21 = '2CTN'
  form.transport = { 'test:31': { splits: { N: [''], O: [''] } } }
  const { wrapper, field } = render(form, true)
  await field('N20-2').trigger('click')
  expect(field('N20-2').attributes('aria-expanded')).toBe('false')
  await field('N20-2').setValue('备用')
  expect(field('N20').element.value).toBe('2CTN')
  expect(form.samples.K21).toBe('2CTN')
  expect(field('O20-2').attributes('role')).toBe('combobox')
  await field('O20-2').setValue('-1')
  expect(wrapper.get('[role="alert"]').text()).toContain('缺陷数')
  await field('O20-2').setValue('2')
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(form.transport['test:31']?.splits).toEqual({ N: ['备用'], O: ['2'] })
})

it('keeps descriptions and defect counts with test IDs when selections move rows', async () => {
  const form = reactive(blankApplication('2026-12-29'))
  form.description = '做老化、运输测试'
  form.items = [31]
  const { wrapper, field } = render(form, true)
  const aging = wrapper.get('[data-test-id="39"] input[type="checkbox"]')
  await field('R20').setValue('运输检查')
  await field('P20').setValue('1')
  await aging.setValue(true)
  expect(field('R20').element.value).toBe('')
  expect(field('P20').element.value).toBe('')
  expect(field('R21').element.value).toBe('运输检查')
  expect(field('P21').element.value).toBe('1')
  await field('R20').setValue('老化检查')
  expect(form.transport?.['test:39']?.R).toBe('老化检查')
  await aging.setValue(false)
  expect(field('R20').element.value).toBe('运输检查')
  expect(field('P20').element.value).toBe('1')
})

it.each([
  ['仅做外观检查', false], ['无需做运输测试报告', false], ['无需做运输测试报告', true],
] as const)('keeps only the application for "%s" (editable=%s)', (description, editable) => {
  const { wrapper } = render({ ...blankApplication('2026-12-29'), description, items: [31] }, editable)
  expect(wrapper.find(appendix).exists()).toBe(false)
  expect(wrapper.findAll('button').some(b => b.text() === '左右并排')).toBe(false)
})
