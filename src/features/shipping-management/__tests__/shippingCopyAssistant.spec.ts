import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { copyWithAssistant, CopyAssistantError } from '../shippingCopyAssistant'

const api = vi.hoisted(() => ({
  downloadLoadingSheet: vi.fn(),
  downloadGeneratedDocAttachment: vi.fn(),
}))
vi.mock('@/api/shippingMail', () => api)

const returnFile = () => ({ filename: '同名.xlsx', blob: new Blob(['workbook']) })
const proof = '0'.repeat(32)
const key = 'b'.repeat(32)
const popup = { closed: false, close: vi.fn() } as unknown as Window
const current = () => true
const origin = 'http://127.0.0.1:20000'

function sendReady(from = popup, at = origin, token = proof) {
  const port = { postMessage: vi.fn(), close: vi.fn(), onmessage: null as null | ((e: unknown) => void) }
  const event = new Event('message')
  Object.assign(event, { source: from, origin: at, data: { type: 'rr-copy-ready', proof: token }, ports: [port] })
  window.dispatchEvent(event)
  return port
}

beforeEach(() => {
  vi.stubGlobal('localStorage', { getItem: vi.fn(() => proof + key) })
  vi.spyOn(window, 'open').mockReturnValue(popup)
  api.downloadLoadingSheet.mockReset().mockImplementation(returnFile)
  api.downloadGeneratedDocAttachment.mockReset().mockImplementation(returnFile)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it.each(['loading', 'truck'] as const)('only sends the entire authorized %s batch to the paired window', async kind => {
  const pending = copyWithAssistant(kind, 'huakang-a', ['a', 'b'], current)
  expect(window.open).toHaveBeenCalledWith(origin + '/shipping-copy', '_blank', expect.any(String))
  sendReady(window)
  sendReady(popup, 'https://unrelated.invalid')
  sendReady(popup, origin, 'bad')
  expect(api.downloadLoadingSheet).not.toHaveBeenCalled()
  expect(api.downloadGeneratedDocAttachment).not.toHaveBeenCalled()
  const port = sendReady()
  sendReady()
  await flushPromises()
  const download = kind === 'truck' ? api.downloadGeneratedDocAttachment : api.downloadLoadingSheet
  expect(download.mock.calls).toEqual([['huakang-a', 'a'], ['huakang-a', 'b']])
  expect(port.postMessage).toHaveBeenCalledTimes(1)
  expect(port.postMessage).toHaveBeenCalledWith({ key, batch: expect.any(Blob) })
  port.onmessage!({ data: { copied: 2 } })
  await expect(pending).resolves.toBe(2)
  expect(port.close).toHaveBeenCalled()
})

it('does not publish the first file after a denied second download', async () => {
  api.downloadLoadingSheet.mockResolvedValueOnce(returnFile()).mockRejectedValueOnce(new Error('无权读取'))
  const pending = copyWithAssistant('loading', 'huaxing', ['a', 'b'], current)
  const port = sendReady()
  await expect(pending).rejects.toThrow('无权读取')
  expect(port.postMessage.mock.calls).toEqual([[{ close: true }]])
})

it('stops when the factory or account changes while reading a file', async () => {
  let active = true
  const pending = copyWithAssistant('truck', 'huaxing', ['a', 'b'], () => active)
  const port = sendReady()
  active = false
  await expect(pending).rejects.toThrow()
  expect(api.downloadGeneratedDocAttachment).toHaveBeenCalledTimes(1)
  expect(port.postMessage.mock.calls).toEqual([[{ close: true }]])
})

it('requires confirmation of all requested files', async () => {
  const pending = copyWithAssistant('loading', 'huaxing', ['a', 'b'], current)
  const port = sendReady()
  await flushPromises()
  port.onmessage!({ data: { copied: 1 } })
  await expect(pending).rejects.toThrow('未确认整批')
})

it('explains missing setup, blocked popup and unavailable helper before downloading files', async () => {
  vi.useFakeTimers()
  vi.mocked(localStorage.getItem).mockReturnValueOnce(null)
  expect(() => copyWithAssistant('loading', 'huaxing', ['a'], current)).toThrow(CopyAssistantError)
  expect(window.open).not.toHaveBeenCalled()
  vi.mocked(window.open).mockReturnValueOnce(null)
  expect(() => copyWithAssistant('loading', 'huaxing', ['a'], current)).toThrow('允许本网站打开')
  const pending = copyWithAssistant('loading', 'huaxing', ['a'], current)
  const check = expect(pending).rejects.toThrow('未连接')
  await vi.advanceTimersByTimeAsync(5100)
  await check
  expect(api.downloadLoadingSheet).not.toHaveBeenCalled()
})

it('rejects non-Excel data and oversize batches before publishing', async () => {
  for (const file of [{ filename: 'unexpected.txt', blob: new Blob(['text']) }, { filename: 'big.xlsx', blob: { size: 64 * 1024 * 1024 } }]) {
    api.downloadLoadingSheet.mockResolvedValueOnce(file)
    const pending = copyWithAssistant('loading', 'huaxing', ['a'], current)
    const port = sendReady()
    await expect(pending).rejects.toThrow()
    expect(port.postMessage.mock.calls).toEqual([[{ close: true }]])
  }
})
