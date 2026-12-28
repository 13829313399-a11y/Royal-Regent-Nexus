// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ShipmentImages from '../components/ShipmentImages.vue'
import { toast } from '../components/ui/toast'
import { compressShipmentImage } from './shipmentImages'
vi.mock('./shipmentImages', () => ({ compressShipmentImage: vi.fn() }))
const compress = vi.mocked(compressShipmentImage)
let unmount: () => void

afterEach(() => {
  unmount()
  compress.mockReset()
  vi.restoreAllMocks()
})
async function openGallery(readOnly = false) {
  const change = vi.fn()
  const view = mount(ShipmentImages, {
    props: { images: ['old', 'other'], onChange: readOnly ? undefined : change },
    global: { stubs: { IndoModal: { template: '<section><slot name="extra" /><slot /></section>' } } },
  })
  unmount = () => view.unmount()
  await view.get('button').trigger('click')
  async function choose() {
    const input = view.get('input')
    Object.defineProperty(input.element, 'files', { value: [new File(['a'], 'a.png'), new File(['b'], 'b.png')] })
    await input.trigger('change')
    await flushPromises()
  }
  return { view, change, choose }
}

it('appends complete multi-file selections once and removes individual images', async () => {
  const { view, change, choose } = await openGallery()
  compress.mockResolvedValueOnce('a').mockResolvedValueOnce('b')
  await choose()
  expect(change).toHaveBeenCalledExactlyOnceWith(['old', 'other', 'a', 'b'])
  await view.findAll('button').find(button => button.text().includes('移除第 1 张'))!.trigger('click')
  expect(change).toHaveBeenLastCalledWith(['other'])
})

it('ignores a pending multi-image selection when the row changes', async () => {
  const { view, change, choose } = await openGallery()
  const warn = vi.spyOn(toast, 'warning')
  let finish!: (image: string) => void
  compress.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
  await choose()
  await view.setProps({ images: ['new-row'] })
  finish('late')
  await flushPromises()
  expect(change).not.toHaveBeenCalled()
  expect(warn).toHaveBeenCalledWith(expect.stringContaining('明细已变化'))
})

it.each(['broken', 'oversized'])('does not submit a partial list when the second picture is %s', async reason => {
  const { change, choose } = await openGallery()
  const error = vi.spyOn(toast, 'error')
  compress.mockResolvedValueOnce('a')
  if (reason === 'broken') compress.mockRejectedValueOnce(new Error('读取失败'))
  else compress.mockResolvedValueOnce('b'.repeat(256 * 1024))
  await choose()
  expect(error).toHaveBeenCalledOnce()
  expect(change).not.toHaveBeenCalled()
})

it('shows all pictures to readers while suppressing all write controls', async () => {
  const { view, change } = await openGallery(true)
  expect(view.findAll('.shipment-gallery img')).toHaveLength(2)
  expect(view.find('input').exists()).toBe(false)
  expect(view.text()).not.toContain('移除')
  await view.get('.shipment-gallery button').trigger('click')
  expect(view.get('.enlarged img').attributes('src')).toEqual('old')
  expect(change).not.toHaveBeenCalled()
})
