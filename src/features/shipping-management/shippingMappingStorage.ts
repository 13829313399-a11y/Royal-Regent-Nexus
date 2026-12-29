import { strFromU8, strToU8, unzlibSync, zlibSync } from 'fflate'

// Keep the factory key and a single atomic setItem. No temporary copy in
// localStorage, which may already be at its limit before the import.
const prefix = 'rr-mapping:zlib:1:'
const compressAt = 32 * 1024

export class MappingStorageError extends Error {}

function errorName(error: unknown) {
  return error && typeof error === 'object' && 'name' in error ? error.name : undefined
}

function quotaExceeded(error: unknown) {
  const name = errorName(error)
  return name === 'QuotaExceededError' || name === 'NS_ERROR_DOM_QUOTA_REACHED'
}

function storageFailure(error: unknown, reason: string) {
  const name = errorName(error)
  if (name === 'SecurityError' || name === 'NotAllowedError') {
    return new MappingStorageError('浏览器禁止访问本地数据。请允许此网站使用本地存储后重试。')
  }
  if (quotaExceeded(error)) {
    return new MappingStorageError('浏览器存储空间不足，原记录已保留。请勿清空网站数据，请先备份已有映射。')
  }
  return new MappingStorageError(reason)
}

function unpack(value: string) {
  if (!value.startsWith(prefix)) return value
  const packed = strToU8(atob(value.slice(prefix.length)), true)
  const bytes = unzlibSync(packed)
  // fflate inflates the stream without checking its zlib Adler-32 trailer.
  // Reject damaged data even if the resulting text is still valid JSON.
  let a = 1
  let b = 0
  for (const byte of bytes) {
    a = (a + byte) % 65521
    b = (b + a) % 65521
  }
  if (new DataView(packed.buffer).getUint32(packed.length - 4) !== b * 65536 + a) {
    throw new Error('Invalid mapping checksum')
  }
  return strFromU8(bytes)
}

export function readMappingArray<T>(key: string, label: string, valid: (entry: unknown) => boolean): T[] {
  let raw: string | null
  try {
    raw = window.localStorage.getItem(key)
  } catch (error) {
    throw storageFailure(error, `无法访问本厂${label}，请检查浏览器的网站权限。`)
  }
  if (raw === null) return []
  try {
    const entries = JSON.parse(unpack(raw))
    if (Array.isArray(entries) && entries.every(valid)) return entries
  } catch {
    // A read error is not an empty register. Never overwrite it on import.
  }
  throw new MappingStorageError(`本厂${label}无法读取，原数据已保留。请勿清空网站数据，请联系管理员核对。`)
}

export function writeMappingArray(key: string, entries: readonly unknown[]) {
  try {
    const json = JSON.stringify(entries)
    if (json.length < compressAt) {
      try {
        window.localStorage.setItem(key, json)
        return
      } catch (error) {
        if (!quotaExceeded(error)) throw error
      }
    }
    const compact = prefix + btoa(strFromU8(zlibSync(strToU8(json), { level: 4 }), true))
    window.localStorage.setItem(key, compact.length < json.length ? compact : json)
  } catch (error) {
    throw storageFailure(error, '浏览器写入失败，原记录已保留。请重试或联系管理员。')
  }
}
