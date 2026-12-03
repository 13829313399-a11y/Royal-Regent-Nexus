export interface Plan {
  id: string
  status: string
  version: number
  anchor: string
  reason: string
  created_at: string
}
export interface Job {
  demand_id: string
  candidate_id: string | null
  machine_id: string
  mold_id: string
  process_version: string
  sequence: number
  locked: boolean
  code: string
  machine: string
  mold: string
  forecast?: Record<string, unknown>
  remove?: boolean
}
export interface Inspection {
  plan: Plan
  revision: number
  stale: boolean
  tasks: Job[]
  issues: { code: string; demand_id?: string; rule: string; reason: string }[]
  diff: {
    demand: string
    demand_id?: string
    before: {
      machine: string
      sequence: number
      locked?: boolean
      start?: string | null
      end?: string | null
    } | null
    after: {
      machine: string
      sequence: number
      locked?: boolean
      start?: string | null
      end?: string | null
    } | null
  }[]
}
