import { onBeforeRouteLeave, type RouteMeta } from 'vue-router'

const key = 'rr:last-login-account'
export interface LastLoginAccount { username: string; displayName: string; savedAt: string }
export function readRecentAccount(): LastLoginAccount | null {
  try {
    const raw = window.localStorage.getItem(key)
    if (!raw) return null
    const value = JSON.parse(raw)
    if (typeof value.username !== 'string' || !value.username.trim()) return null
    return { username: value.username.trim(), displayName: typeof value.displayName === 'string' ? value.displayName : '', savedAt: typeof value.savedAt === 'string' ? value.savedAt : '' }
  } catch { return null }
}
export function saveRecentAccount(user: { username: string; display_name?: string }) {
  try { window.localStorage.setItem(key, JSON.stringify({ username: user.username, displayName: user.display_name || user.username, savedAt: new Date().toISOString() })) } catch { /* Preferences never change authentication success. */ }
}
export function removeRecentAccount() {
  try { window.localStorage.removeItem(key) } catch { /* Restricted browsers can still sign in. */ }
}
// Route metadata is unique to a navigation. A cancelled navigation cannot prefill a later visit.
const loginUsernames = new WeakMap<RouteMeta, string>()
export function useLoginUsernameOnReturn(getUsername: () => string) {
  onBeforeRouteLeave(to => {
    const username = getUsername()
    if (to.name === 'login' && username) loginUsernames.set(to.meta, username)
  })
}
export function takeLoginUsername(meta: RouteMeta) {
  const username = loginUsernames.get(meta) ?? ''
  loginUsernames.delete(meta)
  return username
}
