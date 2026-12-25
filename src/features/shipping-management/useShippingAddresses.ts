import { isShippingFactory } from './contracts'
import { useShippingOptionStorage } from './useShippingOptionStorage'

// Keep the spelling in the document. Ignore PDF spacing around Chinese text and punctuation.
export function addressKey(value: string) {
  const key = value.normalize('NFKC').toLowerCase().replace(/[\u200b-\u200d\ufeff]/g, '').trim()
    .replace(/\s+/g, ' ').replace(/ *([\p{Script=Han}(),:;]) */gu, '$1')
  return /[\p{L}\p{N}]/u.test(key) ? key : ''
}

export function useShippingAddresses(factoryId: () => string) {
  const { readSaved, writeSaved } = useShippingOptionStorage(factoryId, () => 'originPortDetail')

  // Only collect mail results, never keystrokes, short ports or a reopened Excel's address.
  return function collectMailAddresses(values: (string | undefined)[]) {
    if (!isShippingFactory(factoryId())) return
    const addresses = new Map<string, string>()
    for (const raw of values) {
      if (typeof raw !== 'string') continue
      const id = addressKey(raw)
      if (id && !addresses.has(id)) addresses.set(id, raw.trim())
    }
    if (!addresses.size) return
    try {
      const latest = readSaved()
      for (const id of latest.hidden) addresses.delete(id)
      for (const value of latest.added) addresses.delete(addressKey(value))
      if (addresses.size) writeSaved({ ...latest, added: [...addresses.values(), ...latest.added] })
    } catch {
      // The menu reports unavailable storage. Reading a mail must still work.
    }
  }
}
