import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useAuthStore } from '@/stores/auth'
import { getActivePinia } from 'pinia'
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'

type Saved<T> = { owner: string; action: string; payload: T; context?: string }
type Ticket = { owner: string; generation: number; epoch: number; request: string }
export function useSemiCommandScope<T extends { request_id: string }>(key: string) {
  const pinia = getActivePinia()
  const auth = pinia ? useAuthStore(pinia) : undefined
  const stored = ref<Saved<T>>()
  let epoch = 0
  const read = (): Saved<T> | undefined => {
    try {
      const v = JSON.parse(sessionStorage.getItem(key) || 'null')
      return v?.owner && v?.payload?.request_id ? v : undefined
    } catch {
      return undefined
    }
  }
  stored.value = read()
  function persist(value?: Saved<T>) {
    stored.value = value
    try {
      if (value) sessionStorage.setItem(key, JSON.stringify(value))
      else sessionStorage.removeItem(key)
    } catch {
      /* scoped in-memory retry */
    }
  }
  const owner = computed(() => auth?.currentUser?.id)
  const ready = computed(() => !!owner.value && !auth?.isConfirmingSession)
  const pending = computed(() =>
    ready.value && stored.value?.owner === auth?.currentUser?.id ? stored.value : undefined,
  )
  const identity = computed(() =>
    [auth?.currentUser?.id, auth?.authorizationVersion, auth?.isConfirmingSession].join('/'),
  )
  watch(
    identity,
    () => {
      epoch++
      const owner = auth?.currentUser?.id
      if (owner && stored.value && stored.value.owner !== owner) persist(undefined)
    },
    { flush: 'sync', immediate: true },
  )
  function start(action: string, payload: T, context?: string): Ticket | undefined {
    const owner = auth?.currentUser?.id
    if (!owner || !ready.value) return
    if (
      pending.value &&
      (pending.value.context !== context ||
        pending.value.action !== action ||
        pending.value.payload.request_id !== payload.request_id ||
        JSON.stringify(pending.value.payload) !== JSON.stringify(payload))
    )
      return
    persist({ owner, action, payload, context })
    return { owner, generation: getAuthenticationGeneration(), epoch, request: payload.request_id }
  }
  function valid(t: Ticket) {
    return (
      ready.value &&
      auth?.currentUser?.id === t.owner &&
      t.generation === getAuthenticationGeneration() &&
      t.epoch === epoch &&
      pending.value?.payload.request_id === t.request
    )
  }
  function finish(t: Ticket) {
    if (valid(t)) persist(undefined)
  }
  function readTicket() {
    return { owner: auth?.currentUser?.id, generation: getAuthenticationGeneration(), epoch }
  }
  function validRead(t: ReturnType<typeof readTicket>) {
    return (
      ready.value &&
      auth?.currentUser?.id === t.owner &&
      t.generation === getAuthenticationGeneration() &&
      t.epoch === epoch
    )
  }
  onBeforeUnmount(() => {
    epoch++
  })
  return { identity, owner, ready, pending, start, valid, finish, readTicket, validRead }
}
export function uncertainSemiCommand(error: unknown) {
  const status = (error as { response?: { status?: number } })?.response?.status
  return !status || status === 401 || status === 408 || status === 429 || status >= 500
}
