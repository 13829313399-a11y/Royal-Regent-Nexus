import { afterEach, expect, it, vi } from 'vitest'

function mockPreference() {
  let saved: unknown
  const database = {
    transaction: () => {
      const transaction = {
        oncomplete: () => {},
        objectStore: () => ({
          get: () => ({ result: saved }),
          put: (value: unknown) => {
            saved = value
            return { result: 'folder' }
          },
          delete: () => {
            saved = undefined
            return { result: undefined }
          },
        }),
      }
      queueMicrotask(() => transaction.oncomplete())
      return transaction
    },
    close: () => {},
  }
  vi.stubGlobal('indexedDB', {
    open: () => {
      const request = { result: database, onsuccess: () => {} }
      queueMicrotask(() => request.onsuccess())
      return request
    },
  })
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  vi.resetModules()
})

it.each([
  ['so', 'SO排出货单'],
  ['w217', 'W柜单'],
  ['truck', '车的出货单'],
  ['supplement', '补料'],
  ['codeMapping', '货号映射'],
] as const)('remembers the downloads folder and saves %s by module and month without overwriting', async (module, moduleName) => {
  mockPreference()
  vi.setSystemTime(new Date('2026-12-31T16:01:00Z'))
  const files = new Map([['出货单.xls', { size: 20, lastModified: 0 }]])
  const write = vi.fn().mockResolvedValue(undefined)
  const close = vi.fn().mockResolvedValue(undefined)
  const monthFolder = {
    getFileHandle: vi.fn(async (filename: string, options?: { create: boolean }) => {
      if (options?.create && !files.has(filename)) {
        files.set(filename, { size: filename === '出货单 (2).xls' ? 20 : 0, lastModified: Date.now() })
      }
      const data = files.get(filename)
      if (!data) throw new DOMException('missing', 'NotFoundError')
      return {
        getFile: () => Promise.resolve(data),
        createWritable: () => Promise.resolve({ write, close }),
      }
    }),
  }
  const yearFolder = { getDirectoryHandle: vi.fn().mockResolvedValue(monthFolder) }
  const moduleFolder = { getDirectoryHandle: vi.fn().mockResolvedValue(yearFolder) }
  const shippingFolder = { getDirectoryHandle: vi.fn().mockResolvedValue(moduleFolder) }
  const downloadsFolder = {
    name: 'Downloads',
    queryPermission: vi.fn().mockResolvedValue('granted'),
    getDirectoryHandle: vi.fn().mockResolvedValue(shippingFolder),
  }
  const picker = vi.fn().mockResolvedValue(downloadsFolder)
  vi.stubGlobal('showDirectoryPicker', picker)

  let downloads = await import('../downloadBlob')
  await downloads.chooseShippingDownloadFolder()
  expect(picker).toHaveBeenCalledWith({
    id: 'rr-shipping-downloads-folder', startIn: 'downloads', mode: 'readwrite',
  })

  vi.resetModules()
  downloads = await import('../downloadBlob')
  const blob = new Blob(['sheet'])
  await expect(downloads.saveShippingDownload(blob, '出货单.xls', module)).resolves.toEqual({
    message: `已保存到 Downloads/船务表格/${moduleName}/2027年/01月 · 出货单 (3).xls`,
    path: `Downloads/船务表格/${moduleName}/2027年/01月/出货单 (3).xls`,
  })
  expect(downloads.shippingDownloadFolderName.value).toBe('Downloads/船务表格')
  expect(downloadsFolder.getDirectoryHandle).toHaveBeenCalledWith('船务表格', { create: true })
  expect(shippingFolder.getDirectoryHandle).toHaveBeenCalledExactlyOnceWith(moduleName, { create: true })
  expect(moduleFolder.getDirectoryHandle).toHaveBeenCalledWith('2027年', { create: true })
  expect(yearFolder.getDirectoryHandle).toHaveBeenCalledWith('01月', { create: true })
  expect(monthFolder.getFileHandle).toHaveBeenCalledWith('出货单 (3).xls', { create: true })
  expect(monthFolder.getFileHandle).not.toHaveBeenCalledWith('出货单.xls', { create: true })
  expect(write).toHaveBeenCalledWith(blob)
  expect(close).toHaveBeenCalledOnce()
})

it('removes only the untouched placeholder after a write error', async () => {
  mockPreference()
  let placeholder: { size: number; lastModified: number } | undefined
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL() { return 'blob:sheet' }
    static revokeObjectURL() {}
  })
  const abort = vi.fn().mockResolvedValue(undefined)
  const file = {
    getFile: async () => placeholder,
    isSameEntry: async (entry: unknown) => entry === file,
    createWritable: async () => ({ write: vi.fn().mockRejectedValue(new Error('disk full')), abort }),
  }
  const removeEntry = vi.fn().mockResolvedValue(undefined)
  const monthFolder = {
    removeEntry,
    getFileHandle: async (_: string, options?: { create: boolean }) => {
      if (options?.create) placeholder = { size: 0, lastModified: Date.now() }
      if (!placeholder) throw new DOMException('missing', 'NotFoundError')
      return file
    },
  }
  const archive = {
    name: '船务表格', queryPermission: async () => 'granted',
    getDirectoryHandle: vi.fn().mockResolvedValue({ getDirectoryHandle: async () => monthFolder }),
  }
  vi.stubGlobal('showDirectoryPicker', vi.fn().mockResolvedValue(archive))
  const downloads = await import('../downloadBlob')
  await downloads.chooseShippingDownloadFolder()
  await expect(downloads.downloadBlob(new Blob(['sheet']), '补料单.xlsx')).resolves.toContain('已开始使用浏览器下载')
  expect(abort).toHaveBeenCalledOnce()
  expect(removeEntry).toHaveBeenCalledWith('补料单.xlsx')
  expect(archive.getDirectoryHandle).not.toHaveBeenCalledWith('船务表格', { create: true })
  expect(click).toHaveBeenCalledOnce()
})

it('falls back to a browser download when the folder permission expires or is reset', async () => {
  mockPreference()
  const getFileHandle = vi.fn()
  vi.stubGlobal('showDirectoryPicker', vi.fn().mockResolvedValue({
    name: '桌面', queryPermission: vi.fn().mockResolvedValue('denied'), getFileHandle,
  }))
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL() { return 'blob:sheet' }
    static revokeObjectURL() {}
  })
  const downloads = await import('../downloadBlob')
  await downloads.chooseShippingDownloadFolder()
  const blob = new Blob(['sheet'])

  await expect(downloads.saveShippingDownload(blob, '补料单.xlsx', 'supplement')).resolves.toEqual({
    message: '无法保存到 桌面/船务表格，已开始使用浏览器下载 补料单.xlsx',
    path: null,
  })
  expect(getFileHandle).not.toHaveBeenCalled()
  expect(click).toHaveBeenCalledOnce()

  await downloads.useBrowserDownloadFolder()
  vi.resetModules()
  const reloaded = await import('../downloadBlob')
  await expect(reloaded.downloadBlob(blob, '补料单.xlsx')).resolves.toBe('已开始下载 补料单.xlsx')
  expect(reloaded.shippingDownloadFolderName.value).toBe('')
  expect(click).toHaveBeenCalledTimes(2)
})

it('continues downloading when the stored folder is blocked by another tab', async () => {
  vi.stubGlobal('showDirectoryPicker', vi.fn())
  const close = vi.fn()
  const request = { onblocked: () => {}, onsuccess: () => {}, result: { close } }
  vi.stubGlobal('indexedDB', {
    open: () => {
      queueMicrotask(() => request.onblocked())
      return request
    },
  })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL() { return 'blob:sheet' }
    static revokeObjectURL() {}
  })
  const downloads = await import('../downloadBlob')
  await expect(downloads.downloadBlob(new Blob(['sheet']), '车货单.xls', 'truck')).resolves.toContain('车货单.xls')
  expect(click).toHaveBeenCalledOnce()
  request.onsuccess()
  expect(close).toHaveBeenCalledOnce()
})

it.each([new Blob([]), new Blob(['<html>'], { type: 'text/html' })])('rejects an empty or non-file response', async (blob) => {
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const downloads = await import('../downloadBlob')
  await expect(downloads.downloadBlob(blob, '出货单.xls', 'so')).rejects.toThrow('服务器')
  expect(click).not.toHaveBeenCalled()
})

it.each(['session', 'factory'] as const)('does not hand a pending file to the browser after the %s changes', async (boundary) => {
  vi.stubGlobal('showDirectoryPicker', vi.fn())
  const request = { onblocked: () => {} }
  vi.stubGlobal('indexedDB', { open: () => request })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const { advanceAuthenticationGeneration } = await import('@/lib/authenticationGeneration')
  const { downloadBlob } = await import('../downloadBlob')

  let inFactory = true
  const pending = downloadBlob(new Blob(['sheet']), '车货单.xls', 'truck', () => inFactory)
  if (boundary === 'session') advanceAuthenticationGeneration()
  else inFactory = false
  request.onblocked()
  await expect(pending).rejects.toThrow('已切换')
  expect(click).not.toHaveBeenCalled()
})
