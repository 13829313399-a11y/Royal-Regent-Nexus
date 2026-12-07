// @vitest-environment jsdom
import { AxiosError } from 'axios'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '../src/api/client'
import { getStoredSession, saveSession } from '../src/auth/permissions'
import { navigationState } from '../src/auth/navigationState'
import { dismissToast, notices } from '../src/components/ui/toast'

const original = api.defaults.adapter
const owner = {
  nexus: true,
  identity: 'current-test-session',
  token: '',
  displayName: '验收',
  factoryId: 'huaxing',
  userbqrpower: '111111111',
  usereditpower: '111111111',
}
beforeEach(() => {
  const meta = document.createElement('meta')
  meta.name = 'nexus-shipping-base'
  meta.content = '/api/indonesia-shipping/huaxing/app/'
  document.head.append(meta)
  saveSession(owner)
})
afterEach(() => {
  api.defaults.adapter = original
  saveSession(null)
  document.head.querySelector('meta[name=nexus-shipping-base]')?.remove()
  for (const n of notices.value) dismissToast(n.id)
})
function rejectStatus(status: number, headers: Record<string, string> = {}) {
  api.defaults.adapter = async (config) => {
    throw new AxiosError('fixture', undefined, config, undefined, {
      status,
      statusText: 'fixture',
      config,
      data: {},
      headers,
    })
  }
}
it('sets the gateway and owner headers, tracks an outstanding write, then publishes a single refresh', async () => {
  const refreshed = vi.fn()
  window.addEventListener('material-alerts-refresh', refreshed, { once: true })
  let done!: () => void
  api.defaults.adapter = (config) =>
    new Promise((resolve) => {
      expect(config.headers.get('X-Nexus-Shipping')).toBe('1')
      expect(config.headers.get('X-Nexus-Shipping-Identity')).toBe(owner.identity)
      expect(config.headers.has('Authorization')).toBe(false)
      done = () => resolve({ status: 200, statusText: 'OK', config, data: {}, headers: {} })
    })
  const request = api.patch('/purchase/fixtures', {})
  await vi.waitFor(() => expect(done).toBeDefined())
  expect(navigationState().pending).toBe(true)
  done()
  await request
  expect(navigationState().pending).toBe(false)
  expect(refreshed).toHaveBeenCalledOnce()
})
it('keeps version conflicts visible without dropping the owner and requests recheck on business 403', async () => {
  const recheck = vi.fn()
  window.addEventListener('nexus-shipping-recheck', recheck, { once: true })
  rejectStatus(409)
  await expect(
    api.put('/molding-pos/blob', [], { headers: { 'X-Expected-Version': 'old' } }),
  ).rejects.toMatchObject({ response: { status: 409 } })
  expect(notices.value.at(-1)?.text).toContain('数据已被他人修改')
  expect(navigationState().pending).toBe(false)
  expect(getStoredSession()?.identity).toBe(owner.identity)
  rejectStatus(403)
  await expect(api.get('/material-alerts/stats')).rejects.toMatchObject({ response: { status: 403 } })
  expect(recheck).toHaveBeenCalledOnce()
  expect(notices.value).toHaveLength(1)
})
it('locks the embedded document after a 401 and refuses subsequent business requests', async () => {
  rejectStatus(401)
  await expect(api.get('/shipments')).rejects.toMatchObject({ response: { status: 401 } })
  expect(getStoredSession()).toBeNull()
  await expect(api.put('/purchase/fixtures', {})).rejects.toMatchObject({ code: 'ERR_CANCELED' })
})
