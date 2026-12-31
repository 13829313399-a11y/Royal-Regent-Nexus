export type KnownPhone = { id: string; publicKey: string }

// Older desktop browsers stored one phone directly at the account/factory key.
// Keep its ID intact so the phone can still use its original private key.
export function knownPhones(value: unknown): KnownPhone[] {
  const devices = new Map<string, KnownPhone>()
  for (const entry of Array.isArray(value) ? value : [value]) {
    const { id, publicKey } = entry ?? {}
    if (typeof id !== 'string' || !/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/.test(id)) continue
    if (typeof publicKey !== 'string' || !/^[A-Za-z0-9+/]{43}=$/.test(publicKey)) continue
    if (!devices.has(id)) devices.set(id, { id, publicKey })
  }
  return Array.from(devices.values())
}
