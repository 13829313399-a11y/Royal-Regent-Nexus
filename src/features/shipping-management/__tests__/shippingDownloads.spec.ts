import { afterEach, expect, it, vi } from 'vitest'
import type { BulkTruckDraft, LoadingDraft } from '@/api/shippingMail'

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

it('requests only a receipt for both forms and never resubmits an older attachment response', async () => {
  const { http } = await import('@/lib/http')
  const { exportLoadingSheet, exportBulkTruckSheet } = await import('@/api/shippingMail')
  const post = vi.spyOn(http, 'post')
    .mockResolvedValueOnce({ data: { filename: '柜单.xlsx', number: 'D115' }, headers: {} })
    .mockResolvedValueOnce({ data: { filename: '散货.xlsx' }, headers: {} })
    .mockResolvedValueOnce({ data: new Blob(['xls']), headers: {
      'content-disposition': "attachment; filename*=UTF-8''old.xls", 'x-cabinet-number': 'W1',
    } })
  const draft = { taskId: 'task', header: {}, lines: [], totals: {} }
  const cabinet = { ...draft, number: 'D115', cabinetNumberOverride: 'D115' } as LoadingDraft
  await expect(exportLoadingSheet('huaxing', cabinet, 'dk', 'existing')).resolves.toEqual({ filename: '柜单.xlsx', number: 'D115' })
  await expect(exportBulkTruckSheet('huaxing', draft as BulkTruckDraft)).resolves.toMatchObject({ filename: '散货.xlsx' })
  await expect(exportLoadingSheet('huaxing', cabinet)).resolves.toEqual({ filename: 'old.xls', number: 'W1' })
  expect(post).toHaveBeenCalledTimes(3)
  expect(post.mock.calls[0]![1]).toMatchObject({ sheetId: 'existing', cabinetNumberOverride: 'D115' })
  for (const [, body, config] of post.mock.calls) {
    expect(body).toMatchObject({ factory_id: 'huaxing', sourceFactoryId: 'huaxing', taskId: 'task' })
    expect(config?.params).toEqual({ generate_only: true })
    expect(config?.responseType).not.toBe('blob')
  }
})

it('uses the selected site on browser copies, reserving the combined label for pallet reports', async () => {
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL() { return 'blob:report' }
    static revokeObjectURL() {}
  })
  const names: string[] = []
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    names.push(this.download)
  })
  const { downloadBlob } = await import('../downloadBlob')
  const blob = new Blob(['report'])
  for (const site of ['huaxing', 'huadeng', 'huakang-a', 'huakang-b', 'huakang-d', 'all']) {
    await downloadBlob(blob, '报表.xlsx', 'pallets', site)
  }
  await expect(downloadBlob(blob, '报表.xlsx', 'so', 'all')).rejects.toThrow('厂区')
  await expect(downloadBlob(blob, '报表.xlsx', 'truck', '')).rejects.toThrow('厂区')
  expect(names).toEqual(['华兴', '华登', '华康A', '华康B', '华康D', '跨厂汇总'].map(site => site + '-报表.xlsx'))
  await downloadBlob(blob, 'Goliath 盐D180车 出货表.xlsx', 'truck', 'huaxing')
  await downloadBlob(blob, '2026年盐田散货W218车.xlsx', 'truck', 'huaxing')
  expect(names.slice(-2)).toEqual(['Goliath 盐D180车 出货表.xlsx', '华兴-2026年盐田散货W218车.xlsx'])
  await downloadBlob(blob, 'Goliath 盐D180车 客上车 出货表.xlsx', 'truck', 'huaxing')
  await downloadBlob(blob, 'Casdon 盐D155柜 客上车 出货表.xlsx', 'so', 'huadeng')
  await downloadBlob(blob, 'Casdon 盐D155柜 出货表.xlsx', 'so', 'huadeng')
  expect(names.slice(-3)).toEqual([
    'Goliath 盐D180车 客上车 出货表.xlsx', 'Casdon 盐D155柜 客上车 出货表.xlsx', '华登-Casdon 盐D155柜 出货表.xlsx',
  ])
})

it.each([
  ['so', 'SO排出货单'],
  ['w217', 'W柜单'],
  ['truck', '车的出货单'],
  ['supplement', '补料'],
  ['codeMapping', '货号映射'],
  ['customs', '通关一体化资料'],
  ['pallets', '卡板统计'],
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
  const siteFolder = { getDirectoryHandle: vi.fn().mockResolvedValue(moduleFolder) }
  const shippingFolder = { getDirectoryHandle: vi.fn().mockResolvedValue(siteFolder) }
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
  await expect(downloads.saveShippingDownload(blob, '出货单.xls', module, 'huaxing')).resolves.toEqual({
    message: `已保存到 Downloads/船务表格/华兴/${moduleName}/2027年/01月 · 出货单 (3).xls`,
    path: `Downloads/船务表格/华兴/${moduleName}/2027年/01月/出货单 (3).xls`,
  })
  expect(downloads.shippingDownloadFolderName.value).toBe('Downloads/船务表格')
  expect(downloadsFolder.getDirectoryHandle).toHaveBeenCalledWith('船务表格', { create: true })
  expect(shippingFolder.getDirectoryHandle).toHaveBeenCalledExactlyOnceWith('华兴', { create: true })
  expect(siteFolder.getDirectoryHandle).toHaveBeenCalledExactlyOnceWith(moduleName, { create: true })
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
    getDirectoryHandle: vi.fn().mockResolvedValue({ getDirectoryHandle: async () => ({ getDirectoryHandle: async () => ({ getDirectoryHandle: async () => monthFolder }) }) }),
  }
  vi.stubGlobal('showDirectoryPicker', vi.fn().mockResolvedValue(archive))
  const downloads = await import('../downloadBlob')
  await downloads.chooseShippingDownloadFolder()
  await expect(downloads.downloadBlob(new Blob(['sheet']), '补料单.xlsx', 'supplement', 'huadeng')).resolves.toContain('已开始使用浏览器下载')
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

  await expect(downloads.saveShippingDownload(blob, '补料单.xlsx', 'supplement', 'huadeng')).resolves.toEqual({
    message: '无法保存到 桌面/船务表格，已开始使用浏览器下载 华登-补料单.xlsx',
    path: null,
  })
  expect(getFileHandle).not.toHaveBeenCalled()
  expect(click).toHaveBeenCalledOnce()

  await downloads.useBrowserDownloadFolder()
  vi.resetModules()
  const reloaded = await import('../downloadBlob')
  await expect(reloaded.downloadBlob(blob, '补料单.xlsx', 'supplement', 'huadeng')).resolves.toBe('已开始下载 华登-补料单.xlsx')
  expect(reloaded.shippingDownloadFolderName.value).toBe('')
  expect(click).toHaveBeenCalledTimes(2)
  expect(click.mock.contexts.map(link => (link as HTMLAnchorElement).download)).toEqual(['华登-补料单.xlsx', '华登-补料单.xlsx'])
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
  await expect(downloads.downloadBlob(new Blob(['sheet']), '车货单.xls', 'truck', 'huadeng')).resolves.toContain('车货单.xls')
  expect(click).toHaveBeenCalledOnce()
  request.onsuccess()
  expect(close).toHaveBeenCalledOnce()
})

it.each([new Blob([]), new Blob(['<html>'], { type: 'text/html' })])('rejects an empty or non-file response', async (blob) => {
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const downloads = await import('../downloadBlob')
  await expect(downloads.downloadBlob(blob, '出货单.xls', 'so', 'huaxing')).rejects.toThrow('服务器')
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
  const pending = downloadBlob(new Blob(['sheet']), '车货单.xls', 'truck', 'huadeng', () => inFactory)
  if (boundary === 'session') advanceAuthenticationGeneration()
  else inFactory = false
  request.onblocked()
  await expect(pending).rejects.toThrow('已切换')
  expect(click).not.toHaveBeenCalled()
})
