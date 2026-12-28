import {
  computed,
  shallowRef,
  watch,
  onScopeDispose,
  type ComputedRef,
  type InjectionKey,
  type Ref,
} from 'vue'
import { http, getApiErrorMessage } from '@/lib/http'
import { api, revision, type Board } from './model'
import { deliveryDays } from './workflow'

export type JointPick = { id: string; machine: string }
export type JointChange = JointPick & {
  from: string
  fromRank: number
  rank: number
  previous: string
  stock: string
  late: number
  change: string
  setup: number
  previousSetup: number
  prepare: string
  end: string
}
type Kit = {
  last: string | null
  stock: string | null
  late: number | null
  limiting: string | null
}
export type JointBill = {
  owner: string
  bill: string
  count: number
  unknown: number
  before: Kit
  after: Kit
  saved: boolean
  changed: string[]
  others: { id: string; stock: string | null; late: number | null }[]
  remaining: string[]
}
export type TrackSlot = { id: string; prepare: string; start: string; end: string }
export type JointTrack = { machine: string; before: TrackSlot[]; after: TrackSlot[] }
export type JointReceipt = { through: string; changes: JointChange[]; saved: number }
export type JointPreview = {
  through: string
  at: string
  checked: number
  partial: boolean
  limit: number
  bills: JointBill[]
  changes: JointChange[]
  untouched: number
  saved: number
  tracks: JointTrack[]
  reasons: Record<string, string>
  remainingDays: Record<string, number | null>
  options: { id: string; machines: string[] }[]
  offer: (JointPick & { rank: number })[]
}

// Only decide when to start a background read. The server owns eligibility,
// kit membership, all clock comparisons and the proposed order of moves.
export function needsJoint(board: Board, minimum = 2) {
  if (!board.pace) return false
  let possible = 0
  const recorded = new Set(board.shots.map((s) => s.line))
  for (const r of board.rows) {
    if (
      r.owner !== board.factory ||
      r.status !== '已排' ||
      !r.machine ||
      r.locked ||
      r.loan ||
      r.shipment ||
      r.left <= 0 ||
      recorded.has(r.id)
    )
      continue
    if ((deliveryDays(r) || board.pace.lines[r.id]?.estimate?.warning) && ++possible >= minimum)
      return true
  }
  return false
}

export const restoredKits = (plan: JointPreview) => plan.bills.filter((b) => b.saved).length
export function matchesReceipt(
  receipt: JointReceipt | undefined,
  payload: Record<string, unknown>,
) {
  const list = payload.offer
  return (
    !!receipt &&
    receipt.through === payload.through &&
    Array.isArray(list) &&
    !!list.length &&
    list.length === receipt.changes.length &&
    receipt.changes.every(
      ({ id, machine, rank }, n) =>
        list[n]?.id === id && list[n]?.machine === machine && list[n]?.rank === rank,
    )
  )
}

export const jointHintKey: InjectionKey<{
  plan: Readonly<Ref<JointPreview | undefined>>
  computing: Readonly<Ref<boolean>>
  open: () => void
}> = Symbol('joint trial')

export function useJointTrial(
  source: ComputedRef<Board | undefined>,
  failed: (e: unknown) => void,
  pending: ComputedRef<boolean> = computed(() => false),
) {
  const automatic = shallowRef<JointPreview>()
  const selection = shallowRef<JointPick[]>()
  const result = shallowRef<JointPreview>()
  const computing = shallowRef(false)
  const problem = shallowRef('')
  const continuing = shallowRef(false)
  const latest = computed(() => {
    const b = source.value
    return b?.jointAdopted && b.jointAdopted.through === b.pace?.through
      ? b.jointAdopted
      : undefined
  })
  const receipt = computed(() => (continuing.value ? undefined : latest.value))
  const more = computed(() => !!(latest.value && source.value && needsJoint(source.value, 1)))
  const eligible = computed(
    () => source.value && !receipt.value && (more.value || needsJoint(source.value)),
  )
  const visible = computed(() => !!receipt.value || !!eligible.value)
  const label = computed(() => {
    if (pending.value) return '待确认产量'
    if (receipt.value) return '已采纳'
    const a = automatic.value
    if (!a) return computing.value ? '试算中' : ''
    const saved = restoredKits(a)
    return saved ? saved + ' 单可按期' : a.changes.length ? a.changes.length + ' 条可调' : ''
  })
  let active: AbortController | undefined
  function cancel() {
    active?.abort()
    active = undefined
    computing.value = false
  }
  async function calculate(picks?: JointPick[]) {
    cancel()
    problem.value = ''
    selection.value = picks
    result.value = undefined
    const board = source.value
    if (!board?.pace || pending.value || !eligible.value || picks?.length === 0) return
    if (!picks && automatic.value) {
      result.value = automatic.value
      return
    }
    const controller = (active = new AbortController())
    const { signal } = controller
    computing.value = true
    try {
      const { data } = await http.post<JointPreview>(
        api(board.factory) + '/joint-preview',
        {
          ...revision(board),
          actor: board.actor,
          through: board.pace.through,
          ...(picks ? { selection: picks } : {}),
        },
        { signal },
      )
      if (signal.aborted || source.value !== board) return
      if (data.through !== board.pace.through) throw new Error('班次已变化，请重新核对排期。')
      if (!picks) automatic.value = data
      result.value = data
    } catch (e) {
      if (signal.aborted || source.value !== board) return
      problem.value = getApiErrorMessage(e)
      failed(e)
    } finally {
      if (controller === active) {
        active = undefined
        computing.value = false
      }
    }
  }
  function nextGroup() {
    if (!more.value) return
    continuing.value = true
    void calculate()
  }
  function reset() {
    if (continuing.value) {
      continuing.value = false
      automatic.value = undefined
      void calculate()
    } else if (selection.value) void calculate()
  }
  watch(
    [source, pending],
    () => {
      continuing.value = false
      automatic.value = undefined
      void calculate()
    },
    { immediate: true, flush: 'sync' },
  )
  onScopeDispose(cancel)
  return {
    automatic,
    result,
    selection,
    computing,
    problem,
    receipt,
    visible,
    label,
    calculate,
    more,
    continuing,
    nextGroup,
    reset,
  }
}
