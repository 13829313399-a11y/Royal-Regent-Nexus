// One in-memory return context for the current authenticated identity. No business data or tokens in browser storage.
import { getAuthenticationGeneration } from '@/lib/authenticationGeneration'
export type SemiLogIdentity = {
  owner: string | undefined
  authorization: number
  factory: unknown
  context?: string | null
}
export type SemiLogPosition = {
  row: string
  y: number
  search: string
  offset: number
  from: string
  to: string
  kind: string
  actor: string
  state: string
  sort: string
  focus?: boolean
}
let saved: (SemiLogIdentity & SemiLogPosition & { generation: number }) | undefined
function valid(identity: SemiLogIdentity) {
  return (
    !!saved &&
    !!identity.owner &&
    identity.factory === 'huakang-c' &&
    saved.factory === identity.factory &&
    saved.owner === identity.owner &&
    saved.context === identity.context &&
    saved.authorization === identity.authorization &&
    saved.generation === getAuthenticationGeneration()
  )
}
export function rememberSemiLog(identity: SemiLogIdentity, position: SemiLogPosition) {
  saved =
    identity.owner && identity.factory === 'huakang-c'
      ? { ...identity, ...position, generation: getAuthenticationGeneration() }
      : undefined
}
export function hasSemiLog(identity: SemiLogIdentity) {
  return valid(identity)
}
export function takeSemiLog(identity: SemiLogIdentity): SemiLogPosition | undefined {
  const result = valid(identity) ? saved : undefined
  saved = undefined
  return result
}
