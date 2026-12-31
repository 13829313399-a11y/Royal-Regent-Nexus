import type { ApplicationScope } from './factory'
import { knownPhones } from './phoneDevices'

export const phonePreference = (scope: ApplicationScope) =>
  'rr:qa:phone:' + JSON.stringify([scope.userId, scope.factoryId])

export function rememberedPhones(scope: ApplicationScope) {
  try {
    return knownPhones(JSON.parse(localStorage.getItem(phonePreference(scope)) ?? 'null'))
  } catch { return [] }
}

export function phonePaused(scope: ApplicationScope) {
  try { return localStorage.getItem(phonePreference(scope) + ':paused') === '1' }
  catch { return true }
}

export function setPhonePaused(scope: ApplicationScope, paused: boolean) {
  try {
    const key = phonePreference(scope) + ':paused'
    if (paused) localStorage.setItem(key, '1')
    else localStorage.removeItem(key)
    return true
  } catch { return false }
}

export const localPhoneRelay = () => import.meta.env.DEV && ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
