import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick, reactive } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Conversation, Message } from '@/api/collaboration'
import { setPageTitle } from '@/lib/documentTitle'
import { useAuthStore } from '@/stores/auth'
import { useMessagingStore } from '@/stores/messaging'
import CollaborationHost from '../CollaborationHost.vue'
import { resetCapabilityProbe } from '../capabilities'
import { preemptSurface } from '../panelCoordinator'

const control = vi.hoisted(() => ({
  enabled: true,
  server: true,
  get: vi.fn(),
  claim: vi.fn(),
  summary: vi.fn(),
  stream: vi.fn(),
}))
vi.mock('../capabilities', async (actual) => {
  const module = await actual<typeof import('../capabilities')>()
  return {
    ...module,
    get messagingEnabled() {
      return control.enabled
    },
  }
})
vi.mock('@/api/collaboration', () => ({ collaborationApi: { get: control.get } }))
vi.mock('@/api/directory', () => ({ directoryApi: { getSummary: control.summary } }))
vi.mock('../stream', () => ({ consumeStream: control.stream }))
vi.mock('../notificationClaims', () => ({ claimCollaborationNotification: control.claim }))
vi.mock('vue-router', async (actual) => ({
  ...(await actual<typeof import('vue-router')>()),
  useRoute: () => route,
  useRouter: () => ({ push: vi.fn() }),
}))
const route = reactive({
  name: 'internal-quote-desk',
  fullPath: '/quote',
  meta: { requiresAuth: true, fullPage: true },
})
const owner = { user_id: 'a', employment_epoch: 1 }
const pref = {
  motion: 'rich',
  density: 'comfortable',
  sound_enabled: false,
  read_receipts_enabled: false,
  dnd_until: null,
  send_key: 'enter',
  module_shortcuts: [],
  version: 0,
} as const
const peer = {
  id: 'b',
  display_name: '许工',
  available: true,
  org_name: '华兴',
  primary_department: 'engineering',
  avatar_url: '/avatar',
}
const conversation: Conversation = {
  id: 'pair',
  peer,
  last_read_seq: 0,
  last_message_seq: 1,
  revision: 1,
  unread: 1,
  updated_at: '2026-01-01',
  mute_until: null,
  pin_order: 0,
  archived_at: null,
  version: 1,
  peer_read_seq: null,
  last_message: null,
}
const message: Message = {
  id: 'first',
  conversation_id: 'pair',
  message_seq: 1,
  sender_user_id: 'b',
  client_message_id: null,
  kind: 'text',
  body: '样板已核对',
  created_at: '2026-01-01',
  retracted_at: null,
  version: 1,
  reply_to_id: null,
  reply: null,
  attachments: [],
  reference: null,
}
const host = () =>
  mount(CollaborationHost, {
    attachTo: document.body,
    global: {
      stubs: {
        DirectoryPane: { template: '<div>成员列表</div>' },
        ChatPanel: { template: '<div class="connect-chat-main"><button>阅读</button></div>' },
        Transition: false,
      },
    },
  })
async function notify(type = 'message.created') {
  window.dispatchEvent(
    new CustomEvent('collaboration-notification', { detail: { type, id: 'first', conversation_id: 'pair' } }),
  )
  await flushPromises()
}
describe('shared collaboration host', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    resetCapabilityProbe()
    setActivePinia(createPinia())
    preemptSurface(false)
    control.enabled = true
    control.server = true
    Object.assign(route, {
      name: 'internal-quote-desk',
      fullPath: '/quote',
      meta: { fullPage: true, requiresAuth: true },
    })
    useAuthStore().applySession({
      id: 'a',
      username: 'a',
      display_name: '甲',
      internal_member: true,
      roles: [],
      permissions: [],
      grants: [],
      factory_scopes: [],
      department_scopes: [],
      force_password_change: false,
    })
    control.get.mockImplementation(async (path: string) => {
      if (path === '/capabilities') return { enabled: control.server, eligible: true, owner, features: {} }
      if (path === '/bootstrap')
        return {
          owner,
          conversations: { items: [{ ...conversation }], next_cursor: null },
          preferences: { ...pref },
          cursor: 'cursor',
          unread: 1,
        }
      if (path.endsWith('/messages')) return { items: [{ ...message }] }
      if (path.endsWith('/draft')) return { text: '', version: 0, reply_to_id: null, attachment_ids: [] }
      return { owner, events: [], has_more: false, cursor: 'cursor', unread: 1 }
    })
    control.stream.mockImplementation(() => new Promise<void>(() => {}))
    control.claim.mockResolvedValue(true)
    control.summary.mockResolvedValue({ total_members: 1, state_counts: { online: 1 } })
    vi.spyOn(document, 'hasFocus').mockReturnValue(true)
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
    setPageTitle('内部报价台 | Royal Regent Nexus')
  })
  afterEach(() => {
    vi.restoreAllMocks()
    document.body.innerHTML = ''
    resetCapabilityProbe()
  })

  it.each([
    [false, true, 0],
    [true, false, 1],
  ] as const)('keeps directory controls alive for build=%s server=%s', async (build, server, expected) => {
    control.enabled = build
    control.server = server
    const wrapper = host()
    await flushPromises()
    const entry = document.querySelector<HTMLButtonElement>('.connect-entry--edge')!
    expect(entry.title).toBe('成员目录')
    entry.click()
    await nextTick()
    expect(document.querySelector('.connect-chat-side')?.textContent).toContain('成员列表')
    expect(document.querySelector('.connect-side-header')?.textContent).not.toContain('消息')
    window.dispatchEvent(new Event('focus'))
    await flushPromises()
    expect(control.get.mock.calls.map((c) => c[0])).toEqual(expected ? ['/capabilities'] : [])
    expect(control.stream).not.toHaveBeenCalled()
    expect(control.summary).toHaveBeenCalled()
    wrapper.unmount()
  })
  it('restricts the full-page entry to internal business surfaces', async () => {
    const wrapper = host()
    await flushPromises()
    expect(document.querySelector('.connect-entry--edge')).not.toBeNull()
    for (const name of [
      'login',
      'register',
      'change-password',
      'reset-password',
      'forbidden',
      'carton-supplier-carton-mark',
      'material-handover-external',
    ]) {
      route.name = name
      await nextTick()
      expect(document.querySelector('.connect-entry--edge')).toBeNull()
    }
    route.name = 'dashboard'
    route.meta.fullPage = false
    await nextTick()
    expect(document.querySelector('.connect-entry--edge')).toBeNull()
    wrapper.unmount()
  })
  it('preserves page titles, suppresses quiet and focused notices, and removes a retracted notice', async () => {
    const wrapper = host()
    await flushPromises()
    const store = useMessagingStore()
    store.history.pair = [{ ...message }]
    expect(document.title).toBe('(1) 内部报价台 | Royal Regent Nexus')
    setPageTitle('啤办进度追踪 | Royal Regent Nexus')
    expect(document.title).toBe('(1) 啤办进度追踪 | Royal Regent Nexus')
    const future = new Date(Date.now() + 60000).toISOString()
    store.conversations[0]!.mute_until = future
    await notify()
    store.conversations[0]!.mute_until = null
    store.preferences!.dnd_until = future
    await notify()
    store.preferences!.dnd_until = null
    await notify('appreciation.created')
    expect(control.claim).not.toHaveBeenCalled()
    store.selectedId = 'pair'
    store.openPanel('messages')
    await flushPromises()
    document.querySelector<HTMLButtonElement>('.connect-chat-main button')!.focus()
    await notify()
    expect(control.claim).not.toHaveBeenCalled()
    store.closePanel()
    await flushPromises()
    control.claim.mockResolvedValueOnce(false)
    await notify()
    expect(document.querySelector('.connect-notice')).toBeNull()
    await notify()
    expect(document.querySelector('.connect-notice')?.textContent).toContain('许工华兴 · 工程部样板已核对')
    store.history.pair[0]!.retracted_at = '2026-01-01'
    await nextTick()
    expect(document.querySelector('.connect-notice')).toBeNull()
    store.unread = 0
    await nextTick()
    expect(document.title).toBe('啤办进度追踪 | Royal Regent Nexus')
    wrapper.unmount()
  })
  it('applies keyboard and pointer width bounds to the non-modal panel', async () => {
    const wrapper = host()
    await flushPromises()
    useMessagingStore().openPanel()
    await nextTick()
    const handle = document.querySelector<HTMLElement>('[role=separator]')!
    const width = () => handle.getAttribute('aria-valuenow')
    expect(width()).toBe('440')
    for (const [key, expected] of [
      ['Home', '380'],
      ['ArrowRight', '380'],
      ['ArrowLeft', '400'],
      ['End', '560'],
    ]) {
      handle.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
      await nextTick()
      expect(width()).toBe(expected)
    }
    handle.setPointerCapture = vi.fn()
    handle.hasPointerCapture = () => false
    for (const [type, x] of [
      ['pointerdown', 500],
      ['pointermove', 900],
      ['pointerup', 900],
    ] as const) {
      const event = new MouseEvent(type, { bubbles: true, clientX: x, button: 0 })
      Object.defineProperty(event, 'pointerId', { value: 7 })
      handle.dispatchEvent(event)
    }
    await nextTick()
    expect(width()).toBe('380')
    expect(document.body.style.overflow).not.toBe('hidden')
    wrapper.unmount()
  })
})
