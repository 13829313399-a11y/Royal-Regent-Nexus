import { randomUUID } from 'node:crypto'
import nacl from 'tweetnacl'
import type { KnownPhone } from '../../src/features/qa-engineering-tests/applications/phoneDevices'

export type PhoneSettings = { port: number; httpsOrigin?: string }

// Only a server-side setting may opt into a dedicated HTTPS reverse proxy.
// Invalid settings must not silently open a plaintext LAN listener.
export function phoneSettings(env: Record<string, string | undefined>): PhoneSettings | undefined {
  const port = Number(env.QA_PHONE_PORT || 8186)
  if (!Number.isInteger(port) || port < 1024 || port > 65535) return
  const origin = env.QA_PHONE_HTTPS_ORIGIN?.trim()
  if (!origin) return { port }
  try {
    const url = new URL(origin)
    if (url.protocol === 'https:' && url.origin === origin.replace(/\/$/, '') && url.hostname.includes('.'))
      return { port, httpsOrigin: url.origin }
  } catch { /* handled as a configuration error by the desktop */ }
}

function bytes(value: unknown, size: number) {
  if (typeof value !== 'string') return
  const data = Buffer.from(value, 'base64')
  if (data.length === size && data.toString('base64') === value) return data
}

// The phone keeps its private key. The PC stores only a public key and a random
// lookup ID. A new challenge is required on every connection, including reloads.
export function pairing(trusted: KnownPhone[]) {
  const allowed = new Map(trusted.map(phone => [phone.id, phone]))
  let challenge = randomUUID()
  const offerId = randomUUID()
  let enrolled: KnownPhone | undefined
  let connected: KnownPhone | undefined
  const message = () => 'rr-qa-phone-v1/' + challenge
  return {
    get enrolled() { return enrolled },
    get connectedId() { return connected?.id },
    forget(id: string) { allowed.delete(id) },
    prompt(ids: unknown) {
      // Return only a matching lookup ID. The list of other phones stays on the PC.
      const presented = new Set(Array.isArray(ids) ? ids : [])
      const phone = (connected ? [connected] : Array.from(allowed.values())).find(item => presented.has(item.id))
      return { challenge: message(), phoneId: phone?.id, offerId }
    },
    pair(input: { publicKey?: string; challenge: string }) {
      if (input.challenge !== message()) return false
      if (input.publicKey !== undefined) {
        if (!bytes(input.publicKey, 32)) return false
        enrolled = { id: offerId, publicKey: input.publicKey }
        connected = enrolled
      }
      challenge = randomUUID()
      return true
    },
    resume(phoneId: unknown, signature: unknown) {
      if (typeof phoneId !== 'string') return false
      const phone = connected ?? allowed.get(phoneId)
      if (!phone || phone.id !== phoneId) return false
      const proof = bytes(signature, 64)
      if (!proof || !nacl.sign.detached.verify(Buffer.from(message()), proof, Buffer.from(phone.publicKey, 'base64'))) return false
      connected = phone
      challenge = randomUUID()
      return true
    },
  }
}
