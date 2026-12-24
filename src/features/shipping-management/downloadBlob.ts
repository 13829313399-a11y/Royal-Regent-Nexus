import { computed, shallowRef } from 'vue'
import { formatBusinessDate } from '@/lib/dateTime'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
import { isShippingFactory, shippingFactoryProfiles } from './contracts'

interface ShippingDownloadDirectory extends FileSystemDirectoryHandle {
  queryPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
}

interface DirectoryPickerWindow extends Window {
  showDirectoryPicker?: (options: {
    id: string
    startIn: 'downloads'
    mode: 'readwrite'
  }) => Promise<ShippingDownloadDirectory>
}

const pickerWindow = () => window as DirectoryPickerWindow
const shippingArchiveFolder = '船务表格'
const shippingModuleFolders = {
  so: 'SO排出货单',
  w217: 'W柜单',
  truck: '车的出货单',
  supplement: '补料',
  codeMapping: '货号映射',
  customs: '通关一体化资料',
  pallets: '卡板统计',
} as const
export type ShippingDownloadModule = keyof typeof shippingModuleFolders
export type ShippingDownloadReceipt = {
  message: string
  path: string | null
}

const directory = shallowRef<ShippingDownloadDirectory>()
export const shippingDownloadFolderName = computed(() => directory.value ? archiveFolderLabel(directory.value) : '')
let loadingPreference: Promise<void> | undefined
let pendingWrite = Promise.resolve()
const folderPreferenceKey = 'folder'

function archiveFolderLabel(folder: FileSystemDirectoryHandle) {
  return folder.name === shippingArchiveFolder ? folder.name : folder.name + '/' + shippingArchiveFolder
}

export function canChooseShippingDownloadFolder() {
  return typeof window !== 'undefined' && typeof pickerWindow().showDirectoryPicker === 'function'
}

async function directoryPreference<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>) {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('rr-shipping-downloads', 1)
    let blocked = false
    request.onblocked = () => {
      blocked = true
      reject(new Error('下载位置被其他标签页占用'))
    }
    request.onupgradeneeded = () => request.result.createObjectStore('preferences')
    request.onsuccess = () => {
      if (blocked) request.result.close()
      else resolve(request.result)
    }
    request.onerror = () => reject(request.error)
  })
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction('preferences', mode)
      const request = operation(tx.objectStore('preferences'))
      tx.oncomplete = () => resolve(request.result)
      tx.onabort = () => reject(tx.error)
      tx.onerror = () => reject(tx.error || request.error)
    })
  } finally {
    db.close()
  }
}

export function restoreShippingDownloadFolder() {
  if (!canChooseShippingDownloadFolder()) return Promise.resolve()
  loadingPreference ??= directoryPreference<ShippingDownloadDirectory | undefined>(
    'readonly', store => store.get(folderPreferenceKey),
  ).then(value => {
    directory.value = value
  }).catch(() => {
    // An unavailable browser preference still allows regular downloads.
  })
  return loadingPreference
}

export async function chooseShippingDownloadFolder() {
  const browser = pickerWindow()
  if (!browser.showDirectoryPicker) throw new Error('当前浏览器不支持指定文件夹')
  const selected = await browser.showDirectoryPicker({
    id: 'rr-shipping-downloads-folder', startIn: 'downloads', mode: 'readwrite',
  })
  await restoreShippingDownloadFolder()
  await directoryPreference('readwrite', store => store.put(selected, folderPreferenceKey))
  directory.value = selected
}

export async function useBrowserDownloadFolder() {
  await restoreShippingDownloadFolder()
  await directoryPreference('readwrite', store => store.delete(folderPreferenceKey))
  directory.value = undefined
}

async function isUnchangedEmptyFile(file: FileSystemFileHandle, lastModified: number) {
  const current = await file.getFile()
  return current.size === 0 && current.lastModified === lastModified
}

async function writeToFolder(folder: FileSystemDirectoryHandle, filename: string, blob: Blob, verifyContext: () => void) {
  const safeName = filename.replace(/[<>:"/\\|?*\x00-\x1f]/g, '_').trim().replace(/[. ]+$/, '') || '船务表格'
  const dot = safeName.lastIndexOf('.')
  const stem = dot > 0 ? safeName.slice(0, dot) : safeName
  const extension = dot > 0 ? safeName.slice(dot) : ''
  for (let version = 1; ; version++) {
    verifyContext()
    const candidate = version === 1 ? safeName : stem + ' (' + version + ')' + extension
    try {
      await folder.getFileHandle(candidate)
      continue
    } catch (error) {
      if (!(error instanceof DOMException)) throw error
      if (error.name === 'TypeMismatchError') continue
      if (error.name !== 'NotFoundError') throw error
    }
    const startedAt = Date.now()
    const file = await folder.getFileHandle(candidate, { create: true })
    const initial = await file.getFile()
    // An external app may have created this name since the existence check.
    if (initial.size !== 0) continue
    if (initial.lastModified < startedAt - 2000) throw new Error('无法确认目标文件是新建的')
    let writable: FileSystemWritableFileStream | undefined
    try {
      writable = await file.createWritable()
      await writable.write(blob)
      if (!await isUnchangedEmptyFile(file, initial.lastModified)) {
        await writable.abort()
        continue
      }
      verifyContext()
      await writable.close()
    } catch (error) {
      await writable?.abort().catch(() => {})
      try {
        const entry = await folder.getFileHandle(candidate)
        if (await file.isSameEntry(entry) && await isUnchangedEmptyFile(entry, initial.lastModified)) {
          await folder.removeEntry(candidate)
        }
      } catch {
        // The entry may have moved or permission may have expired.
      }
      throw error
    }
    return candidate
  }
}

export function validateShippingDownload(blob: Blob) {
  if (!blob.size) throw new Error('服务器返回了空文件，请稍后重试')
  if (/^(?:text\/html|application\/(?:problem\+)?json)(?:;|$)/i.test(blob.type)) {
    throw new Error('服务器没有返回可下载的文件，请刷新页面后重试')
  }
}

export async function saveShippingDownload(
  blob: Blob, filename: string, module: ShippingDownloadModule, factoryId: string,
  isCurrent?: () => boolean, browserDownload = startBrowserDownload,
): Promise<ShippingDownloadReceipt> {
  validateShippingDownload(blob)
  const site = isShippingFactory(factoryId) ? shippingFactoryProfiles[factoryId].label
    : module === 'pallets' && factoryId === 'all' ? '跨厂汇总' : ''
  if (!site) throw new Error('请选择船务厂区后再下载')
  const pickup = (module === 'truck' || module === 'so') && filename.endsWith('客上车 出货表.xlsx')
  const dTruck = module === 'truck' && /D[0-9]+车 出货表\.xlsx$/.test(filename)
  const browserName = pickup || dTruck ? filename : `${site}-${filename}`
  const generation = getAuthenticationGeneration()
  const verifyContext = () => {
    if (getAuthenticationGeneration() !== generation) throw new Error('登录会话已切换，请重新下载')
    if (isCurrent && !isCurrent()) throw new Error('当前厂区或页面已切换，请重新下载')
  }
  await restoreShippingDownloadFolder()
  verifyContext()
  const folder = directory.value
  if (folder) {
    const archiveLabel = archiveFolderLabel(folder)
    const save = async () => {
      verifyContext()
      if (await folder.queryPermission({ mode: 'readwrite' }) !== 'granted') throw new Error('下载目录需要重新授权')
      const date = formatBusinessDate(new Date().toISOString())
      const subfolders = [site, shippingModuleFolders[module], date.slice(0, 4) + '年', date.slice(5, 7) + '月']
      let target: FileSystemDirectoryHandle = folder.name === shippingArchiveFolder
        ? folder
        : await folder.getDirectoryHandle(shippingArchiveFolder, { create: true })
      for (const subfolder of subfolders) {
        verifyContext()
        target = await target.getDirectoryHandle(subfolder, { create: true })
      }
      const saved = await writeToFolder(target, filename, blob, verifyContext)
      const path = [archiveLabel, ...subfolders].join('/')
      return { message: '已保存到 ' + path + ' · ' + saved, path: path + '/' + saved }
    }
    try {
      const write = pendingWrite.then(() => navigator.locks
        ? navigator.locks.request('rr-shipping-downloads', save)
        : save())
      pendingWrite = write.then(() => {}, () => {})
      return await write
    } catch {
      verifyContext()
      browserDownload(blob, browserName)
      return { message: '无法保存到 ' + archiveLabel + '，已开始使用浏览器下载 ' + browserName, path: null }
    }
  }
  browserDownload(blob, browserName)
  return { message: '已开始下载 ' + browserName, path: null }
}

export async function downloadBlob(blob: Blob, filename: string, module: ShippingDownloadModule, factoryId: string, isCurrent?: () => boolean): Promise<string> {
  return (await saveShippingDownload(blob, filename, module, factoryId, isCurrent)).message
}

function startBrowserDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  try {
    clickDownloadLink(url, filename)
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000)
  }
}

export function clickDownloadLink(url: string, filename: string) {
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  document.body.appendChild(link)
  try {
    link.click()
  } finally {
    link.remove()
  }
}
