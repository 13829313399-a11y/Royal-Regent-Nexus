import { collaborationApi, type Capabilities } from '@/api/collaboration'
import { useAuthStore } from '@/stores/auth'

export const messagingEnabled = import.meta.env.VITE_COLLABORATION_ENABLED !== 'false'
let probe: { owner: string; promise: Promise<Capabilities> } | undefined

export function resetCapabilityProbe() {
  probe = undefined
}

export function messagingCapabilities() {
  const auth = useAuthStore()
  const user = auth.currentUser
  const owner = JSON.stringify([
    user?.id,
    user?.identity?.employment_epoch,
    user?.identity?.effective_context_key,
    auth.authorizationVersion,
  ])
  if (probe?.owner === owner) return probe.promise
  const request = collaborationApi.get<Capabilities>('/capabilities')
  probe = { owner, promise: request }
  void request.then(
    (result) => {
      if (probe?.promise === request && result.enabled) probe = undefined
    },
    () => {
      if (probe?.promise === request) probe = undefined
    },
  )
  return request
}
