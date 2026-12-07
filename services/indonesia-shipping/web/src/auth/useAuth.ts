import {
  computed,
  defineComponent,
  inject,
  onUnmounted,
  provide,
  shallowRef,
  type InjectionKey,
  type PropType,
} from 'vue'
import { api } from '../api/client'
import { nexusBase, nexusBusinessUrl } from '../deployment'
import {
  getStoredSession,
  hasBits,
  isAdminSession,
  PERMISSION_MODULES,
  saveSession,
  subscribeSession,
  type AuthSession,
  type ModuleKey,
} from './permissions'
import { installNexusSessionSync } from './nexusSessionSync'
import { confirmNavigation } from './navigationState'

export function createShippingAuth() {
  const session = shallowRef<AuthSession | null>(getStoredSession())
  const loading = shallowRef(!!nexusBase() || !!session.value)
  let started: Promise<void> | undefined
  let stopSync: (() => void) | undefined
  let unsubscribe: (() => void) | undefined
  let disposed = false
  function commit(value: AuthSession | null) {
    saveSession(value)
    session.value = getStoredSession()
  }
  function initialize() {
    if (started) return started
    started = new Promise<void>((resolve) => {
      const settled = () => {
        loading.value = false
        resolve()
      }
      if (nexusBase()) {
        const sessionRequest = { timeout: 15000, skipErrorToast: true }
        unsubscribe = subscribeSession((value) => {
          session.value = value
        })
        stopSync = installNexusSessionSync(
          async () => (await api.get<AuthSession>('/session', sessionRequest)).data,
          settled,
        )
      } else {
        const stored = session.value
        if (!stored?.token) {
          settled()
          return
        }
        void api
          .get('/users/me')
          .then(({ data }) => {
            if (!disposed)
              commit({
                ...stored,
                displayName: data.displayName,
                userbqrpower: data.userbqrpower,
                usereditpower: data.usereditpower,
              })
          })
          .catch(() => {
            if (!disposed) commit(null)
          })
          .finally(settled)
      }
    })
    return started
  }
  async function login(username: string, password: string) {
    if (nexusBase()) throw new Error('请使用 Nexus 账号入口')
    const { data } = await api.post<AuthSession>('/auth/login', { username, password })
    if (!disposed)
      commit({
        token: data.token,
        displayName: data.displayName,
        userbqrpower: data.userbqrpower,
        usereditpower: data.usereditpower,
      })
  }
  async function logout() {
    if (nexusBase() && !(await confirmNavigation())) return
    commit(null)
    if (nexusBase()) (window.top ?? window).location.href = nexusBusinessUrl()
  }
  function has(key: ModuleKey, bits: 'userbqrpower' | 'usereditpower') {
    const module = PERMISSION_MODULES.find((m) => m.key === key)
    return !!module && hasBits(session.value?.[bits], module.positions)
  }
  function dispose() {
    disposed = true
    stopSync?.()
    unsubscribe?.()
    if (nexusBase()) saveSession(null)
  }
  return {
    session,
    loading,
    initialize,
    login,
    logout,
    dispose,
    isAdmin: computed(() => isAdminSession(session.value)),
    canAccess: (key: ModuleKey) => has(key, 'userbqrpower'),
    canEdit: (key: ModuleKey) => has(key, 'userbqrpower') && has(key, 'usereditpower'),
  }
}
export type ShippingAuth = ReturnType<typeof createShippingAuth>
const key: InjectionKey<ShippingAuth> = Symbol('indonesia-shipping-auth')
export const AuthProvider = defineComponent({
  name: 'AuthProvider',
  props: { auth: { type: Object as PropType<ShippingAuth>, required: true } },
  setup(props, { slots }) {
    provide(key, props.auth)
    void props.auth.initialize()
    onUnmounted(props.auth.dispose)
    return () => slots.default?.()
  },
})
export function useAuth() {
  const auth = inject(key)
  if (!auth) throw new Error('缺少 AuthProvider')
  return auth
}
