import type { TransportPhoto } from './transportPhotos'

// Use the same factory/account prefix and immutable revision as the page record.
async function request<T>(mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>) {
  const db = await new Promise<IDBDatabase>((resolve, reject) => {
    const open = indexedDB.open('rr.qa.transportPhotos.v1', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('photos')
    open.onsuccess = () => resolve(open.result)
    open.onerror = () => reject(open.error)
  })
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction('photos', mode)
      const result = run(tx.objectStore('photos'))
      tx.oncomplete = () => resolve(result.result)
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}

export const transportPhotoStore = {
  load: (key: string) => request<unknown>('readonly', store => store.get(key)),
  save: (key: string, photos: TransportPhoto[]) => request('readwrite', store => store.add(photos, key)),
  remove: (key: string) => request('readwrite', store => store.delete(key)),
}
