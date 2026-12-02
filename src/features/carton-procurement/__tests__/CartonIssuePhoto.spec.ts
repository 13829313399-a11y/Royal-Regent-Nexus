import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CartonIssuePhoto from '../CartonIssuePhoto.vue'

const recognize = vi.hoisted(() => vi.fn())
vi.mock('../issuePhoto', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../issuePhoto')>()),
  readIssuePhoto: recognize,
}))

const photo = new File(['synthetic image'], 'issue-note.jpg', { type: 'image/jpeg' })
const position = {
  id: 'bin1', poNumber: 'RL-007', itemNo: 'ITEM-008', balance: 12,
  customer: '演练客户', packagingType: '外箱', specification: '25*20*15',
  paperQuality: 'A33', location: '仓 A-01', unit: '个',
}

function mountPhoto() {
  return mount(CartonIssuePhoto, {
    attachTo: document.body,
    props: { factory: 'huaxing', existingDocument: '', disabled: false, positions: [position] },
  })
}

function submitPhoto(input: HTMLInputElement) {
  Object.defineProperty(input, 'files', { configurable: true, value: [photo] })
  input.dispatchEvent(new Event('change', { bubbles: true }))
}

async function choosePath(label: string) {
  await flushPromises()
  const button = [...dialog().querySelectorAll('button')].find(element => element.textContent?.includes(label))
  if (!button) throw Error("Expected photo recognition button")
  button.click()
  await flushPromises()
}

function dialog() {
  const element = document.querySelector<HTMLElement>('[role="dialog"]')
  if (!element) throw Error('Expected the requisition review dialogue')
  return element
}

beforeEach(() => {
  recognize.mockReset()
  const NativeURL = URL
  vi.stubGlobal('URL', class extends NativeURL {
    static createObjectURL() { return 'blob:synthetic-issue-photo' }
    static revokeObjectURL() { return undefined }
  })
  vi.stubGlobal('Image', class {
    src = ''
    naturalWidth = 80
    naturalHeight = 60
    decode() { return Promise.resolve() }
  })
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    { fillRect: vi.fn(), drawImage: vi.fn() } as unknown as CanvasRenderingContext2D,
  )
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(
    callback => callback(new Blob(['encoded'], { type: 'image/jpeg' })),
  )
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('CartonIssuePhoto review', () => {
  it('disables repeat uploads and only applies chosen stock as a draft', async () => {
    let finish!: (value: object) => void
    recognize.mockReturnValue(new Promise(resolve => { finish = resolve }))
    const wrapper = mountPhoto()
    try {
      const input = wrapper.get<HTMLInputElement>('[aria-label="选择领料单照片"]').element
      submitPhoto(input)
      await flushPromises()
      expect(recognize).not.toHaveBeenCalled()
      await choosePath('确认照片并识别')
      expect(dialog().querySelector('[role="status"]')?.textContent).toContain('正在识别领料单')
      expect(input.disabled).toBe(true)
      submitPhoto(input)
      await flushPromises()
      expect(recognize).toHaveBeenCalledTimes(1)
      expect(recognize.mock.calls[0][0]).toBe('huaxing')
      expect(recognize.mock.calls[0][3]).toBe(true)
      finish({ document_no: '0007', rotation: 0, has_header: true, rows: [{
        contract_no: 'RL-007', item_no: 'ITEM-008', requested_quantity: '3',
        evidence: 'RL-007 · ITEM-008', top: .33, bottom: .43,
      }] })
      await flushPromises()
      const panel = dialog()
      const match = panel.querySelector<HTMLInputElement>('input[type="checkbox"]')!
      expect(match.checked).toBe(false)
      const apply = [...panel.querySelectorAll('button')].find(button => button.textContent?.includes('带入发料'))!
      expect(apply.disabled).toBe(true)
      match.click()
      await flushPromises()
      expect(panel.textContent).toContain('领料数参考 3')
      apply.click()
      await flushPromises()
      expect(wrapper.emitted('apply')).toEqual([[{ documentNo: '0007', positions: ['bin1'], requested: { bin1: '3' } }]])
    } finally {
      wrapper.unmount()
    }
  })

  it('shows a photo-specific timeout and offers manual searching in the same dialogue', async () => {
    recognize.mockRejectedValue({ isAxiosError: true, code: 'ECONNABORTED' })
    const wrapper = mountPhoto()
    try {
      const input = wrapper.get<HTMLInputElement>('[aria-label="选择领料单照片"]').element
      submitPhoto(input)
      await choosePath('只用本机识别')
      expect(recognize.mock.calls[0][3]).toBe(false)
      const panel = dialog()
      expect(panel.querySelector('[role="alert"]')?.textContent).toContain('输入合同或货号')
      expect(input.disabled).toBe(false)
      const lookup = panel.querySelector<HTMLInputElement>('[aria-label="第 1 行货号"]')!
      lookup.value = 'ITEM-008'
      lookup.dispatchEvent(new Event('input', { bubbles: true }))
      await flushPromises()
      expect(panel.textContent).toContain('仓 A-01')
      expect(wrapper.emitted('apply')).toBeUndefined()
    } finally {
      wrapper.unmount()
    }
  })
  it('ignores a result returned after the warehouse changes factory', async () => {
    let finish!: (value: object) => void
    recognize.mockReturnValue(new Promise(resolve => { finish = resolve }))
    const wrapper = mountPhoto()
    try {
      submitPhoto(wrapper.get<HTMLInputElement>('[aria-label="选择领料单照片"]').element)
      await choosePath('确认照片并识别')
      const signal: AbortSignal = recognize.mock.calls[0][2]
      await wrapper.setProps({ factory: 'huakang-a' })
      expect(signal.aborted).toBe(true)
      finish({ document_no: 'OLD', rows: [], rotation: 0 })
      await flushPromises()
      expect(document.querySelector('[role="dialog"]')).toBeNull()
      expect(wrapper.emitted('apply')).toBeUndefined()
    } finally {
      wrapper.unmount()
    }
  })
})
