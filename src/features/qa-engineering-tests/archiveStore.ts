import type { ApplicationScope } from './applications/factory'
import type { ArchiveFile } from './archiveWorkbook'

type RemovedSource = { key: string }
export type ArchiveChange = ArchiveFile | RemovedSource

// Only this account's archive maintains copies and exclusions. Test orders,
// application records and desktop files remain managed by their original modules.
export function archiveStore(scope: ApplicationScope) {
  const name = 'rr.qa.archive.v1:' + scope.factoryId + ':' + encodeURIComponent(scope.userId)
  async function run<T>(mode: IDBTransactionMode, signal: AbortSignal,
    operation: (metadata: IDBObjectStore, files: IDBObjectStore) => IDBRequest<T> | undefined) {
    signal.throwIfAborted()
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const open = indexedDB.open(name, 1)
      open.onupgradeneeded = () => {
        const metadata = open.result.createObjectStore('records', { keyPath: 'key' })
        metadata.createIndex('fingerprint', 'fingerprint', { unique: true })
        open.result.createObjectStore('files')
      }
      open.onsuccess = () => resolve(open.result)
      open.onerror = () => reject(open.error)
    })
    try {
      signal.throwIfAborted()
      return await new Promise<T | undefined>((resolve, reject) => {
        const tx = db.transaction(['records', 'files'], mode)
        const abort = () => { try { tx.abort() } catch { /* Commit already completed. */ } }
        signal.addEventListener('abort', abort, { once: true })
        tx.onabort = () => {
          signal.removeEventListener('abort', abort)
          reject(tx.error || new Error('文件操作已取消。'))
        }
        try {
          const result = operation(tx.objectStore('records'), tx.objectStore('files'))
          tx.oncomplete = () => {
            signal.removeEventListener('abort', abort)
            resolve(result?.result)
          }
        } catch (error) {
          abort()
          reject(error)
        }
      })
    } finally {
      db.close()
    }
  }
  return {
    async list(signal: AbortSignal) {
      return await run<ArchiveChange[]>('readonly', signal, meta => meta.getAll()) ?? []
    },
    async load(key: string, signal: AbortSignal) {
      const copy = await run<ArrayBuffer>('readonly', signal, (_, files) => files.get(key))
      if (!copy) throw new Error('文件已移除，请刷新列表。')
      return new Uint8Array(copy)
    },
    async add(entry: ArchiveFile, buffer: ArrayBuffer, signal: AbortSignal) {
      await run('readwrite', signal, (meta, files) => {
        meta.add(entry)
        files.add(buffer, entry.key)
        return undefined
      })
    },
    async remove(keys: string[], signal: AbortSignal) {
      await run('readwrite', signal, (meta, files) => {
        for (const key of keys) {
          if (key.startsWith('file:')) {
            meta.delete(key)
            files.delete(key)
          } else {
            meta.put({ key })
          }
        }
        return undefined
      })
    },
  }
}
